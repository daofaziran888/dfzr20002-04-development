"""审核委托领域引擎：审核权委托、审核待办失效判定与审核签结。

围绕「展位 + 方案」限定的委托范围维护三类数据：
- review_delegation：委托单（生效中 / 已结束）
- review_todo：审核待办（待处理 / 已失效 / 已完成）
- review_signoff：审核签结（有效 / 已失效），是搭建物料领料资格的唯一凭据

规则见 docs/design-review-delegation.md。
"""
from __future__ import annotations

import copy
import time
from typing import Any

from app.store import store

DELEGATION_TABLE = "review_delegation"
TODO_TABLE = "review_todo"
SIGNOFF_TABLE = "review_signoff"

DELEGATION_ACTIVE = "生效中"
DELEGATION_ENDED = "已结束"

TODO_PENDING = "待处理"
TODO_INVALID = "已失效"
TODO_DONE = "已完成"

SIGNOFF_VALID = "有效"
SIGNOFF_INVALID = "已失效"


# ---------- 基础查询 ----------

def delegations() -> list[dict[str, Any]]:
    return store.rows(DELEGATION_TABLE)


def todos() -> list[dict[str, Any]]:
    return store.rows(TODO_TABLE)


def signoffs() -> list[dict[str, Any]]:
    return store.rows(SIGNOFF_TABLE)


def find_delegation(delegation_id: int) -> dict[str, Any] | None:
    return store.find(DELEGATION_TABLE, delegation_id)


def find_signoff(signoff_id: int) -> dict[str, Any] | None:
    return store.find(SIGNOFF_TABLE, signoff_id)


def design_booth_no(design: dict[str, Any]) -> str:
    return str(design.get("备注说明", "")).strip()


def active_delegation(design_id: int) -> dict[str, Any] | None:
    """返回方案当前生效中的委托（最新一份），没有则 None。"""
    matches = [
        d for d in delegations()
        if int(d.get("design_id", 0)) == design_id and d.get("状态") == DELEGATION_ACTIVE
    ]
    return matches[-1] if matches else None


def current_reviewer(design_id: int) -> str:
    """方案当前审核人：生效委托的受托人优先，否则取方案行上的审核人。"""
    delegation = active_delegation(design_id)
    if delegation:
        return str(delegation.get("受托审核人", ""))
    design = store.find("design", design_id)
    return str(design.get("审核人", "")) if design else ""


def reviewer_suspended(design_id: int) -> bool:
    """委托结束且未重新委托时审核权悬空，任何人都不能领取新审批。"""
    design = store.find("design", design_id)
    if design is None:
        return True
    if active_delegation(design_id):
        return False
    has_history = any(int(d.get("design_id", 0)) == design_id for d in delegations())
    return has_history


# ---------- 审核待办 ----------

def _next_code(prefix: str, rows: list[dict[str, Any]]) -> str:
    return f"{prefix}{len(rows) + 1:04d}"


def open_review_todo(
    design_id: int,
    *,
    source: str,
    reviewer: str = "",
    delegation_id: int | None = None,
) -> dict[str, Any] | None:
    """为方案打开一笔审核待办；审核权悬空或没有审核人时不生成。"""
    design = store.find("design", design_id)
    if design is None:
        return None
    reviewer = reviewer or current_reviewer(design_id)
    if not reviewer:
        return None
    row = {
        "id": store.next_id(TODO_TABLE),
        "审核任务编号": _next_code("TODO-", todos()),
        "design_id": design_id,
        "展位编号": design_booth_no(design),
        "审核人": reviewer,
        "生成来源": source,
        "状态": TODO_PENDING,
        "失效原因": "",
        "delegation_id": delegation_id,
        "创建时间": time.time(),
    }
    todos().append(row)
    store.event_log.record(
        module=TODO_TABLE,
        entry_id=row["id"],
        action="生成审核待办",
        after=copy.deepcopy(row),
        extra={"booth_no": row["展位编号"], "design_id": design_id, "reviewer": reviewer},
    )
    store.rebuild_indices()
    return row


def _invalidate_todos(
    design_id: int,
    *,
    reason: str,
    exclude_id: int | None = None,
) -> list[dict[str, Any]]:
    invalidated: list[dict[str, Any]] = []
    for todo in todos():
        if int(todo.get("design_id", 0)) != design_id:
            continue
        if todo.get("状态") != TODO_PENDING:
            continue
        if exclude_id is not None and int(todo.get("id", 0)) == exclude_id:
            continue
        todo["状态"] = TODO_INVALID
        todo["失效原因"] = reason
        invalidated.append(todo)
        store.event_log.record(
            module=TODO_TABLE,
            entry_id=int(todo.get("id", 0)),
            action="待办失效",
            after=copy.deepcopy(todo),
            extra={"booth_no": todo.get("展位编号", ""), "design_id": design_id, "reason": reason},
        )
    return invalidated


def list_todos(reviewer: str | None = None) -> list[dict[str, Any]]:
    rows = todos()
    if reviewer:
        rows = [t for t in rows if str(t.get("审核人", "")) == reviewer]
    return list(rows)


# ---------- 发起 / 结束委托 ----------

def create_delegation(
    *,
    booth_no: str,
    design_id: int,
    delegate: str,
    operator: str,
    reason: str = "",
) -> dict[str, Any]:
    booth_no = str(booth_no or "").strip()
    delegate = str(delegate or "").strip()
    operator = str(operator or "").strip()
    if not booth_no:
        return {"ok": False, "reason": "委托必须选定展位"}
    if not delegate:
        return {"ok": False, "reason": "委托必须指定受托审核人"}
    booth = store.find_booth(booth_no)
    if booth is None:
        return {"ok": False, "reason": f"展位 {booth_no} 不存在"}
    design = store.find("design", design_id)
    if design is None:
        return {"ok": False, "reason": f"设计方案 {design_id} 不存在"}
    if design_booth_no(design) != booth_no:
        return {"ok": False, "reason": f"方案 {design_id} 不属于展位 {booth_no}，委托范围必须限定在选定展位及方案"}

    current = current_reviewer(design_id)
    if current and delegate == current:
        return {"ok": False, "reason": "受托审核人与当前审核人相同，无需委托"}
    existing = active_delegation(design_id)
    if existing is not None:
        return {
            "ok": False,
            "reason": f"方案 {design_id} 已存在生效中的委托（{existing.get('受托审核人', '')}），请先结束原委托",
        }

    original_reviewer = current or str(design.get("负责人", ""))
    delegation = {
        "id": store.next_id(DELEGATION_TABLE),
        "委托编号": _next_code("DELE-", delegations()),
        "展位编号": booth_no,
        "design_id": design_id,
        "原审核人": original_reviewer,
        "受托审核人": delegate,
        "委托操作人": operator,
        "状态": DELEGATION_ACTIVE,
        "委托原因": reason,
        "委托时间": time.time(),
        "结束时间": None,
    }
    delegations().append(delegation)

    # 委托生效：原审核人（含已打开）的待办全部失效，给受托人开新待办。
    invalidated = _invalidate_todos(design_id, reason=f"审核权委托给{delegate}，原待办失效")
    new_todo = None
    if design.get("status") == "待确认":
        new_todo = open_review_todo(
            design_id,
            source="审核委托",
            reviewer=delegate,
            delegation_id=delegation["id"],
        )

    design["审核人"] = delegate
    store.event_log.record(
        module=DELEGATION_TABLE,
        entry_id=delegation["id"],
        action="发起审核委托",
        after=copy.deepcopy(delegation),
        extra={
            "booth_no": booth_no,
            "design_id": design_id,
            "original_reviewer": original_reviewer,
            "delegate": delegate,
            "invalidated_todos": [t.get("id") for t in invalidated],
        },
    )
    store.rebuild_indices()
    return {
        "ok": True,
        "reason": f"展位 {booth_no} 方案 {design_id} 的审核权已委托给 {delegate}",
        "delegation": delegation,
        "invalidated_todos": invalidated,
        "new_todo": new_todo,
    }


def end_delegation(delegation_id: int, *, operator: str, reason: str = "") -> dict[str, Any]:
    delegation = find_delegation(delegation_id)
    if delegation is None:
        return {"ok": False, "reason": f"委托单 {delegation_id} 不存在"}
    if delegation.get("状态") != DELEGATION_ACTIVE:
        return {"ok": False, "reason": "委托已结束，不能重复结束"}

    design_id = int(delegation.get("design_id", 0))
    _invalidate_todos(design_id, reason="委托结束，受托待办失效")
    delegation["状态"] = DELEGATION_ENDED
    delegation["结束时间"] = time.time()
    delegation["结束操作人"] = str(operator or "").strip()
    delegation["结束原因"] = reason

    design = store.find("design", design_id)
    if design is not None:
        # 审核权悬空：不自动还给原审核人，原审核人不能再领取新审批。
        design["审核人"] = ""

    store.event_log.record(
        module=DELEGATION_TABLE,
        entry_id=delegation_id,
        action="结束审核委托",
        after=copy.deepcopy(delegation),
        extra={
            "booth_no": delegation.get("展位编号", ""),
            "design_id": design_id,
            "operator": operator,
            "review_suspended": True,
        },
    )
    store.rebuild_indices()
    return {
        "ok": True,
        "reason": "委托已结束，审核权悬空，需重新发起委托后才能继续审核",
        "delegation": delegation,
    }


# ---------- 审核提交与签结 ----------

def submit_review(design_id: int) -> dict[str, Any]:
    """方案提交确认后调用：按当前审核人生成待办，悬空时不生成。"""
    design = store.find("design", design_id)
    if design is None:
        return {"ok": False, "reason": f"设计方案 {design_id} 不存在"}
    if reviewer_suspended(design_id):
        return {"ok": True, "reason": "审核权悬空，等待负责人重新委托", "todo": None}
    todo = open_review_todo(design_id, source="提交确认")
    return {"ok": True, "reason": "已生成审核待办", "todo": todo}


def can_review(design_id: int, reviewer: str) -> tuple[bool, str, dict[str, Any] | None]:
    """审核准入：必须是当前审核人且名下有该方案的有效待办。"""
    design = store.find("design", design_id)
    if design is None:
        return False, f"设计方案 {design_id} 不存在", None
    reviewer = str(reviewer or "").strip()
    if not reviewer:
        return False, "缺少审核办理人", None
    if reviewer_suspended(design_id):
        return False, "审核权悬空（委托已结束），请等待负责人重新委托", None
    current = current_reviewer(design_id)
    if reviewer != current:
        return False, f"{reviewer} 不是方案 {design_id} 的当前审核人（当前审核人：{current or '无'}），不能提交审核", None
    todo = next(
        (
            t for t in todos()
            if int(t.get("design_id", 0)) == design_id
            and str(t.get("审核人", "")) == reviewer
            and t.get("状态") == TODO_PENDING
        ),
        None,
    )
    if todo is None:
        return False, f"{reviewer} 名下没有方案 {design_id} 的有效审核待办（待办已失效或已完成）", None
    return True, "", todo


def complete_review(
    design_id: int,
    reviewer: str,
    *,
    conclusion: str = "审核通过",
) -> dict[str, Any]:
    allowed, reason, todo = can_review(design_id, reviewer)
    if not allowed:
        # 原审核人在委托后仍尝试提交：只把其本人名下的待办判失效，
        # 受托审核人的有效待办不受影响（同一份审批只作废原审核人那一笔）。
        for stale in todos():
            if (
                int(stale.get("design_id", 0)) == design_id
                and str(stale.get("审核人", "")) == reviewer
                and stale.get("状态") == TODO_PENDING
            ):
                stale["状态"] = TODO_INVALID
                stale["失效原因"] = f"{reviewer} 已无审核权，提交不被受理"
                store.event_log.record(
                    module=TODO_TABLE,
                    entry_id=int(stale.get("id", 0)),
                    action="待办失效",
                    after=copy.deepcopy(stale),
                    extra={
                        "booth_no": stale.get("展位编号", ""),
                        "design_id": design_id,
                        "reason": stale["失效原因"],
                    },
                )
        return {"ok": False, "reason": reason}

    design = store.find("design", design_id)
    delegation = active_delegation(design_id)
    booth_no = design_booth_no(design)
    signoff = {
        "id": store.next_id(SIGNOFF_TABLE),
        "签结编号": _next_code("SIGN-", signoffs()),
        "design_id": design_id,
        "展位编号": booth_no,
        "审核人": reviewer,
        "审核结论": conclusion,
        "delegation_id": delegation.get("id") if delegation else None,
        "状态": SIGNOFF_VALID,
        "签结时间": time.time(),
    }
    signoffs().append(signoff)

    todo_id = int(todo.get("id", 0))
    todo["状态"] = TODO_DONE
    todo["失效原因"] = ""
    _invalidate_todos(design_id, reason="审核已完成，其余待办失效", exclude_id=todo_id)

    store.event_log.record(
        module=SIGNOFF_TABLE,
        entry_id=signoff["id"],
        action="审核签结",
        after=copy.deepcopy(signoff),
        extra={"booth_no": booth_no, "design_id": design_id, "reviewer": reviewer},
    )
    store.rebuild_indices()
    return {"ok": True, "reason": "审核通过并生成签结", "signoff": signoff, "todo": todo}


# ---------- 领料签结校验 ----------

def material_booth_no(material: dict[str, Any]) -> str:
    return str(material.get("备注说明", "")).strip()


def validate_pickup_signoff(material_id: int, signoff_id: int | None) -> dict[str, Any]:
    """领料资格：必须关联有效签结，且签结展位与物料展位一致。"""
    material = store.find("material", material_id)
    if material is None:
        return {"ok": False, "reason": f"物料 {material_id} 不存在"}
    if not signoff_id:
        return {"ok": False, "reason": "领料必须关联一笔有效的审核签结"}
    signoff = find_signoff(int(signoff_id))
    if signoff is None:
        return {"ok": False, "reason": f"签结 {signoff_id} 不存在"}
    if signoff.get("状态") != SIGNOFF_VALID:
        return {"ok": False, "reason": f"签结 {signoff.get('签结编号', signoff_id)} 已失效，不能作为领料凭据"}
    booth_no = material_booth_no(material)
    if str(signoff.get("展位编号", "")) != booth_no:
        return {
            "ok": False,
            "reason": f"签结属于展位 {signoff.get('展位编号', '')}，与物料所属展位 {booth_no} 不一致，不能领料",
        }
    return {"ok": True, "reason": "签结校验通过", "signoff": signoff, "booth_no": booth_no}
