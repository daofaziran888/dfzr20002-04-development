"""搭建物料领域服务：物料配额数量校验、领用时检查设计方案是否已审核。

领料资格与审核签结绑定：
- 「领用物料」必须在 options 里携带 signoff_id；
- 签结必须有效，且签结所属展位与物料所属展位（备注说明中的展位编号）一致；
- 领料成功后物料行记录关联签结，事件日志留存该次签结的领料授权。
"""
from __future__ import annotations

import copy
from typing import Any

from app.services import delegation
from app.services.base import BaseModuleService
from app.store import store


class MaterialService(BaseModuleService):
    MODULE = "material"
    ENTITY = "物料"
    OPERATION_TERM = "领用物料"
    LIST_FIELDS = ["物料名称", "规格型号", "配额数量", "所属施工", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["物料名称", "规格型号", "配额数量"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"领用物料": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["design"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        try:
            qty = int(str(values.get("配额数量", "0")).strip())
            if qty <= 0:
                errors.append("配额数量必须大于0")
        except (ValueError, AttributeError):
            errors.append("配额数量格式不正确")
        return errors

    def validate_action(self, entry_id: int, action: str) -> tuple[bool, str]:
        if action == "领用物料":
            material = store.find(self.MODULE, entry_id)
            if material is None:
                return False, "物料不存在"
            # 基础门禁：系统内至少要有一张已审核方案；最终资格以签结校验为准。
            designs = store.rows("design")
            confirmed_designs = [d for d in designs if d.get("status") == "已确认"]
            if not confirmed_designs:
                return False, "暂无已审核的设计方案，不能领用物料"
        return True, ""

    def run_action(
        self,
        entry_id: int,
        action: str,
        *,
        operator: str = "",
        remark: str = "",
        options: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "领用物料":
            options = options or {}
            signoff_id = options.get("signoff_id")
            if signoff_id in (None, ""):
                return None, "领料必须关联一笔有效的审核签结"
            try:
                signoff_id = int(signoff_id)
            except (TypeError, ValueError):
                return None, "签结编号格式不正确"

            check = delegation.validate_pickup_signoff(entry_id, signoff_id)
            if not check["ok"]:
                return None, check["reason"]
            signoff = check["signoff"]

            entry, message = super().run_action(
                entry_id, action, operator=operator, remark=remark, options=options
            )
            if entry is not None:
                before_state = copy.deepcopy(entry)
                entry["关联签结编号"] = signoff.get("签结编号")
                entry["关联签结id"] = signoff.get("id")
                store.event_log.record(
                    module=self.MODULE,
                    entry_id=entry_id,
                    action="领料签结授权",
                    before=before_state,
                    after=copy.deepcopy(entry),
                    extra={
                        "booth_no": check.get("booth_no", ""),
                        "signoff_id": signoff.get("id"),
                        "signoff_no": signoff.get("签结编号"),
                        "operator": operator,
                    },
                )
                store.rebuild_indices()
                return entry, (
                    f"物料已凭签结 {signoff.get('签结编号')} 领用"
                    f"（展位 {check.get('booth_no', '')}）"
                )
            return entry, message

        return super().run_action(
            entry_id, action, operator=operator, remark=remark, options=options
        )

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = self.related_rows("material")
        total_qty = sum(int(str(r.get("配额数量", "0")).strip()) for r in rows)
        base["total_quota"] = total_qty
        return base
