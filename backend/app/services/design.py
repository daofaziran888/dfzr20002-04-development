"""方案设计领域服务：搭建合规校验、用电负荷与展位关联、审核方案后联动物料领用。

审核动作接入审核委托引擎（app.services.delegation）：
- 提交确认：按当前审核人生成审核待办，委托结束审核权悬空时不生成；
- 审核方案：必须由当前有效审核人凭有效待办办理，办理后生成审核签结，
  作为搭建物料领料的资格凭据。
"""
from __future__ import annotations

import copy
from typing import Any

from app.services import delegation
from app.services.base import BaseModuleService
from app.store import store


class DesignService(BaseModuleService):
    MODULE = "design"
    ENTITY = "设计方案"
    OPERATION_TERM = "审核方案"
    LIST_FIELDS = ["设计风格", "结构材料", "搭建高度", "用电负荷", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["设计风格", "结构材料", "搭建高度", "用电负荷"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"审核方案": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["booth", "electrical", "material"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        try:
            height = float(str(values.get("搭建高度", "0")).replace("米", "").replace("m", "").strip())
            if height <= 0:
                errors.append("搭建高度必须大于0")
        except (ValueError, AttributeError):
            errors.append("搭建高度格式不正确")
        try:
            load = float(str(values.get("用电负荷", "0")).replace("kW", "").replace("W", "").strip())
            if load <= 0:
                errors.append("用电负荷必须大于0")
        except (ValueError, AttributeError):
            errors.append("用电负荷格式不正确")
        return errors

    def validate_action(self, entry_id: int, action: str) -> tuple[bool, str]:
        if action == "审核方案":
            design = store.find(self.MODULE, entry_id)
            if design is None:
                return False, "设计方案不存在"
        return True, ""

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, errors = super().create_entry(values)
        if entry is not None:
            # 模块约定：负责人执行审核；登记时把负责人登记为初始审核人，
            # 委托生效后由审核委托引擎切换为受托审核人。
            entry["审核人"] = str(values.get("负责人", "")).strip()
        return entry, errors

    def run_action(
        self,
        entry_id: int,
        action: str,
        *,
        operator: str = "",
        remark: str = "",
        options: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        design = store.find(self.MODULE, entry_id)
        if design is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "审核方案":
            # 审核准入：当前审核人 + 有效待办；委托后原审核人在此被拦截，
            # 其名下待办维持/置为「已失效」。
            result = delegation.complete_review(entry_id, operator)
            if not result["ok"]:
                return None, result["reason"]
            signoff = result["signoff"]

            before_state = copy.deepcopy(design)
            design["status"] = "已确认"
            design["pending"] = False
            design["abnormal"] = False
            store.event_log.record(
                module=self.MODULE,
                entry_id=entry_id,
                action="审核方案",
                before=before_state,
                after=copy.deepcopy(design),
                extra={
                    "booth_no": signoff.get("展位编号", ""),
                    "reviewer": operator,
                    "signoff_id": signoff.get("id"),
                    "signoff_no": signoff.get("签结编号"),
                },
            )
            store.rebuild_indices()
            return design, f"设计方案已由{operator}审核，签结编号 {signoff.get('签结编号')}"

        entry, message = super().run_action(
            entry_id, action, operator=operator, remark=remark, options=options
        )
        if entry is not None and action == "提交确认":
            # 进入待确认后按当前审核人开待办；审核权悬空时等待重新委托。
            delegation.submit_review(entry_id)
            entry = store.find(self.MODULE, entry_id)
        return entry, message

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        confirmed = [r for r in rows if r.get("status") == "已确认"]
        total_load = sum(
            float(str(r.get("用电负荷", "0")).replace("kW", "").replace("W", "").strip())
            for r in confirmed
            if str(r.get("用电负荷", "0")).replace("kW", "").replace("W", "").strip()
        )
        base["total_design_load_kw"] = total_load
        return base
