"""审核委托与领料签结场景测试。

完整剧本（题设）：
甲已打开 BOOT-A01 第一版方案开始审核 → 负责人把审核委托给乙 →
同一份审批在甲乙两边都出现待办 → 甲提交被拒且待办失效 →
乙收到该笔审批并审核通过生成签结 → 木工班凭该次签结取得领料权限 →
委托结束后甲不能再领取新审批；BOOT-A02 仍由原审批人办理。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import delegation
from app.services.material import MaterialService
from app.services.design import DesignService
from app.store import store

BOOTH_A01 = "BOOT-A01"
BOOTH_A02 = "BOOT-A02"
JIA = "审核员甲"
YI = "审核员乙"
OWNER = "负责人张策展"
CARPENTER = "木工班"


def _design_values(booth_no: str, reviewer: str) -> dict:
    return {
        "设计风格": "测试科技风",
        "结构材料": "铝合金",
        "搭建高度": "6",
        "用电负荷": "80",
        "登记编号": "DESI-TEST",
        "负责人": reviewer,
        "生效版本": "v1.0",
        "备注说明": booth_no,
    }


class ReviewDelegationScenarioTest(unittest.TestCase):
    """题设完整剧本的端到端核对。"""

    def setUp(self):
        self.created_ids: dict[str, list[int]] = {
            "design": [], "material": [],
            delegation.DELEGATION_TABLE: [],
            delegation.TODO_TABLE: [],
            delegation.SIGNOFF_TABLE: [],
        }
        self.design_svc = DesignService()
        self.material_svc = MaterialService()

        # 第一版方案：草稿状态，审核人甲。
        entry, errors = self.design_svc.create_entry(_design_values(BOOTH_A01, JIA))
        self.assertEqual([], errors, f"方案登记失败：{errors}")
        self.design_id = int(entry["id"])
        self.created_ids["design"].append(self.design_id)
        store.find("design", self.design_id)["审核人"] = JIA

        # 木工班要领的板材（属于 BOOT-A01）。
        material, errors = self.material_svc.create_entry({
            "物料名称": "测试木工板材",
            "规格型号": "18mm多层板",
            "配额数量": 50,
            "所属施工": "木工",
            "登记编号": "MATE-TEST",
            "负责人": "刘施工",
            "生效版本": "v1.0",
            "备注说明": BOOTH_A01,
        })
        self.assertEqual([], errors, f"物料登记失败：{errors}")
        self.material_id = int(material["id"])
        self.created_ids["material"].append(self.material_id)

    def tearDown(self):
        for table, ids in self.created_ids.items():
            rows = store.rows(table)
            for row_id in ids:
                target = next((r for r in rows if int(r.get("id", 0)) == row_id), None)
                if target is not None:
                    rows.remove(target)
        store.rebuild_indices()

    def _track_new_rows(self):
        """登记 setUp 之后引擎自动产生的待办/签结/委托 id，便于 tearDown 清理。"""
        for table in (delegation.DELEGATION_TABLE, delegation.TODO_TABLE, delegation.SIGNOFF_TABLE):
            known = set(self.created_ids[table])
            for row in store.rows(table):
                if int(row.get("id", 0)) not in known:
                    self.created_ids[table].append(int(row["id"]))
                    known.add(int(row["id"]))

    def test_full_delegation_review_and_pickup_scenario(self):
        # 1) 甲打开第一版方案：提交确认，进入待确认，甲名下生成待办。
        entry, message = self.design_svc.run_action(self.design_id, "提交确认")
        self.assertIsNotNone(entry, message)
        self.assertEqual("待确认", entry["status"])
        self._track_new_rows()

        jia_todos = [t for t in delegation.list_todos(reviewer=JIA)
                     if int(t["design_id"]) == self.design_id]
        self.assertEqual(1, len(jia_todos), "甲提交后应出现一笔待办")
        self.assertEqual(delegation.TODO_PENDING, jia_todos[0]["状态"])
        self.assertEqual(JIA, delegation.current_reviewer(self.design_id))

        # 2) 木工班此时尝试领板材：没有有效签结，必须被拒。
        entry, message = self.material_svc.run_action(
            self.material_id, "领用物料", operator=CARPENTER, options={}
        )
        self.assertIsNone(entry)
        self.assertIn("签结", message)

        # 3) 负责人把 BOOT-A01 该方案的审核委托给乙（只覆盖选定展位及方案）。
        result = delegation.create_delegation(
            booth_no=BOOTH_A01,
            design_id=self.design_id,
            delegate=YI,
            operator=OWNER,
            reason="负责人临时调整",
        )
        self.assertTrue(result["ok"], result.get("reason"))
        self._track_new_rows()
        delegation_id = int(result["delegation"]["id"])

        # 3.1) 同一份审批在甲乙两边都出现过待办。
        all_todos = [t for t in delegation.todos() if int(t["design_id"]) == self.design_id]
        reviewers = {t["审核人"] for t in all_todos}
        self.assertIn(JIA, reviewers)
        self.assertIn(YI, reviewers)

        # 3.2) 甲的待办已失效，乙收到一笔有效待办。
        jia_todo = next(t for t in all_todos if t["审核人"] == JIA)
        yi_todo = next(t for t in all_todos if t["审核人"] == YI)
        self.assertEqual(delegation.TODO_INVALID, jia_todo["状态"], "甲的待办应在委托生效时失效")
        self.assertTrue(jia_todo["失效原因"])
        self.assertEqual(delegation.TODO_PENDING, yi_todo["状态"], "乙应收到新的审核待办")
        self.assertEqual("审核委托", yi_todo["生成来源"])
        self.assertEqual(YI, delegation.current_reviewer(self.design_id))

        # 4) 甲手上的审核提交：无权办理，被拒；甲待办维持失效。
        entry, message = self.design_svc.run_action(
            self.design_id, "审核方案", operator=JIA
        )
        self.assertIsNone(entry, "委托生效后甲提交审核必须被拒")
        self.assertIn("当前审核人", message)
        jia_todo = next(t for t in delegation.todos()
                        if int(t["design_id"]) == self.design_id and t["审核人"] == JIA)
        self.assertEqual(delegation.TODO_INVALID, jia_todo["状态"])
        self.assertEqual(
            "待确认", store.find("design", self.design_id)["status"],
            "甲的无效提交不能改变方案状态",
        )

        # 5) 乙收到的就是这一笔审批，并完成审核，生成有效签结。
        entry, message = self.design_svc.run_action(
            self.design_id, "审核方案", operator=YI
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual("已确认", entry["status"])
        self._track_new_rows()

        yi_todo = next(t for t in delegation.todos()
                       if int(t["design_id"]) == self.design_id and t["审核人"] == YI)
        self.assertEqual(delegation.TODO_DONE, yi_todo["状态"], "乙的待办应已完成")
        signoffs = [s for s in delegation.signoffs() if int(s["design_id"]) == self.design_id]
        self.assertEqual(1, len(signoffs), "审核通过应生成一笔签结")
        signoff = signoffs[0]
        self.assertEqual(delegation.SIGNOFF_VALID, signoff["状态"])
        self.assertEqual(BOOTH_A01, signoff["展位编号"])
        self.assertEqual(YI, signoff["审核人"])
        self.assertEqual(delegation_id, signoff["delegation_id"], "签结应回溯到本次委托")

        # 6) 木工班凭该次签结取得 BOOT-A01 板材的领料权限。
        entry, message = self.material_svc.run_action(
            self.material_id,
            "领用物料",
            operator=CARPENTER,
            options={"signoff_id": int(signoff["id"])},
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual("已确认", entry["status"])
        self.assertEqual(signoff["签结编号"], entry.get("关联签结编号"))

        # 6.1) 无签结仍不能领料（再登记一张板材验证）。
        other, errors = self.material_svc.create_entry({
            "物料名称": "测试木方", "规格型号": "40x60", "配额数量": 20,
            "所属施工": "木工", "登记编号": "MATE-TEST2", "负责人": "刘施工",
            "生效版本": "v1.0", "备注说明": BOOTH_A01,
        })
        self.assertEqual([], errors)
        self.created_ids["material"].append(int(other["id"]))
        blocked, reason = self.material_svc.run_action(
            int(other["id"]), "领用物料", operator=CARPENTER, options={}
        )
        self.assertIsNone(blocked)
        self.assertIn("签结", reason)

        # 7) 委托结束：审核权悬空，原审核人甲不能再领取新审批。
        result = delegation.end_delegation(delegation_id, operator=OWNER)
        self.assertTrue(result["ok"], result.get("reason"))
        self.assertTrue(delegation.reviewer_suspended(self.design_id))
        self.assertEqual("", delegation.current_reviewer(self.design_id))

        # 7.1) 方案再提交确认（模拟新版本/重新送审）时不生成任何待办，
        #      甲也无法通过审核动作领取该审批。
        design = store.find("design", self.design_id)
        design["status"] = "待确认"
        design["pending"] = True
        result = delegation.submit_review(self.design_id)
        self.assertIsNone(result["todo"], "审核权悬空时不应生成待办")
        blocked, reason = self.design_svc.run_action(
            self.design_id, "审核方案", operator=JIA
        )
        self.assertIsNone(blocked)
        self.assertIn("悬空", reason)

        # 7.2) 重新委托后审核才能继续。
        result = delegation.create_delegation(
            booth_no=BOOTH_A01, design_id=self.design_id,
            delegate=YI, operator=OWNER, reason="重新委托",
        )
        self.assertTrue(result["ok"], result.get("reason"))
        self._track_new_rows()
        self.assertFalse(delegation.reviewer_suspended(self.design_id))
        self.assertEqual(YI, delegation.current_reviewer(self.design_id))


class DelegationScopeAndGuardTest(unittest.TestCase):
    """委托范围与边界规则校验。"""

    def setUp(self):
        self.created_ids: dict[str, list[int]] = {
            "design": [], "material": [],
            delegation.DELEGATION_TABLE: [],
            delegation.TODO_TABLE: [],
            delegation.SIGNOFF_TABLE: [],
        }
        self.svc = DesignService()
        entry, _ = self.svc.create_entry(_design_values(BOOTH_A01, JIA))
        self.design_id = int(entry["id"])
        self.created_ids["design"].append(self.design_id)
        store.find("design", self.design_id)["审核人"] = JIA
        self.svc.run_action(self.design_id, "提交确认")

    def tearDown(self):
        for table, ids in self.created_ids.items():
            rows = store.rows(table)
            for row_id in ids:
                target = next((r for r in rows if int(r.get("id", 0)) == row_id), None)
                if target is not None:
                    rows.remove(target)
        store.rebuild_indices()

    def _track(self):
        for table in (delegation.DELEGATION_TABLE, delegation.TODO_TABLE, delegation.SIGNOFF_TABLE):
            known = set(self.created_ids[table])
            for row in store.rows(table):
                if int(row.get("id", 0)) not in known:
                    self.created_ids[table].append(int(row["id"]))
                    known.add(int(row["id"]))

    def test_delegation_rejects_booth_design_mismatch(self):
        """委托只覆盖选定展位及方案：方案与展位不匹配直接拒绝。"""
        result = delegation.create_delegation(
            booth_no=BOOTH_A02, design_id=self.design_id,
            delegate=YI, operator=OWNER,
        )
        self.assertFalse(result["ok"])
        self.assertIn("不属于展位", result["reason"])

    def test_delegation_rejects_unknown_booth_and_same_reviewer(self):
        result = delegation.create_delegation(
            booth_no="BOOT-X99", design_id=self.design_id,
            delegate=YI, operator=OWNER,
        )
        self.assertFalse(result["ok"])
        result = delegation.create_delegation(
            booth_no=BOOTH_A01, design_id=self.design_id,
            delegate=JIA, operator=OWNER,
        )
        self.assertFalse(result["ok"])
        self.assertIn("相同", result["reason"])

    def test_duplicate_active_delegation_rejected(self):
        result = delegation.create_delegation(
            booth_no=BOOTH_A01, design_id=self.design_id,
            delegate=YI, operator=OWNER,
        )
        self.assertTrue(result["ok"])
        self._track()
        again = delegation.create_delegation(
            booth_no=BOOTH_A01, design_id=self.design_id,
            delegate="审核员丙", operator=OWNER,
        )
        self.assertFalse(again["ok"])
        self.assertIn("生效中", again["reason"])

    def test_a02_remains_with_original_reviewer(self):
        """BOOT-A02 没有委托，原审批人（设计2负责人陈设计）的审核链路不受影响。"""
        a02 = store.find("design", 2)
        self.assertIsNotNone(a02)
        self.assertIsNone(delegation.active_delegation(2), "A02 不应存在委托")
        self.assertFalse(delegation.reviewer_suspended(2), "A02 审核权不应悬空")

        # A02 重新送审时，原审核人仍能拿到待办并完成审核。
        original_reviewer = a02.get("负责人", "")
        a02["审核人"] = original_reviewer
        a02["status"] = "待确认"
        a02["pending"] = True
        result = delegation.submit_review(2)
        self.assertIsNotNone(result["todo"])
        self.assertEqual(original_reviewer, result["todo"]["审核人"])
        self._track()

        allowed, reason, todo = delegation.can_review(2, original_reviewer)
        self.assertTrue(allowed, reason)
        done = delegation.complete_review(2, original_reviewer)
        self.assertTrue(done["ok"], done.get("reason"))
        self._track()
        # 恢复种子状态。
        a02["status"] = "已确认"
        a02["pending"] = False
        a02["审核人"] = ""

    def test_pickup_rejects_cross_booth_and_invalid_signoff(self):
        """领料签结：跨展位签结、失效签结都不能授权。"""
        # 先在 A01 走完委托审核，拿到一笔 A01 签结。
        delegation.create_delegation(
            booth_no=BOOTH_A01, design_id=self.design_id,
            delegate=YI, operator=OWNER,
        )
        self._track()
        done = delegation.complete_review(self.design_id, YI)
        self.assertTrue(done["ok"])
        self._track()
        signoff = done["signoff"]

        # A02 的物料（种子物料3）不能用 A01 的签结领料。
        check = delegation.validate_pickup_signoff(3, int(signoff["id"]))
        self.assertFalse(check["ok"])
        self.assertIn("不一致", check["reason"])

        # 签结失效后同样不能领料。
        signoff["状态"] = delegation.SIGNOFF_INVALID
        check = delegation.validate_pickup_signoff(1, int(signoff["id"]))
        self.assertFalse(check["ok"])
        self.assertIn("失效", check["reason"])
        signoff["状态"] = delegation.SIGNOFF_VALID

        # 同展位有效签结可以授权 A01 物料（种子物料1）。
        check = delegation.validate_pickup_signoff(1, int(signoff["id"]))
        self.assertTrue(check["ok"], check.get("reason"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
