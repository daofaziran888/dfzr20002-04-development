"""审核委托路由：委托发起/结束、审核待办与审核签结查询。

固定路径统一挂在 /api/exhibition 前缀下，先于通用资源路由注册，
避免被 /api/{module} 动态路径抢占。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services import delegation

router = APIRouter(prefix="/api/exhibition", tags=["审核委托"])


class DelegationPayload(BaseModel):
    booth_no: str
    design_id: int
    delegate: str
    operator: str = ""
    reason: str = ""


class DelegationEndPayload(BaseModel):
    operator: str = ""
    reason: str = ""


@router.get("/delegations")
def list_delegations(status: str | None = Query(default=None)) -> dict[str, Any]:
    rows = delegation.delegations()
    if status:
        rows = [row for row in rows if row.get("状态") == status]
    active = sum(1 for row in delegation.delegations() if row.get("状态") == delegation.DELEGATION_ACTIVE)
    return {"items": rows, "total": len(rows), "active_count": active}


@router.post("/delegations")
def create_delegation(payload: DelegationPayload) -> dict[str, Any]:
    result = delegation.create_delegation(
        booth_no=payload.booth_no,
        design_id=payload.design_id,
        delegate=payload.delegate,
        operator=payload.operator,
        reason=payload.reason,
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["reason"])
    return result


@router.post("/delegations/{delegation_id}/end")
def end_delegation(delegation_id: int, payload: DelegationEndPayload) -> dict[str, Any]:
    result = delegation.end_delegation(
        delegation_id, operator=payload.operator, reason=payload.reason
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["reason"])
    return result


@router.get("/review-todos")
def list_review_todos(
    reviewer: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    rows = delegation.list_todos(reviewer=reviewer)
    if status:
        rows = [row for row in rows if row.get("状态") == status]
    return {
        "items": rows,
        "total": len(rows),
        "pending_count": sum(1 for row in rows if row.get("状态") == delegation.TODO_PENDING),
    }


@router.get("/review-signoffs")
def list_review_signoffs(
    booth_no: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    rows = delegation.signoffs()
    if booth_no:
        rows = [row for row in rows if str(row.get("展位编号", "")) == booth_no]
    if status:
        rows = [row for row in rows if row.get("状态") == status]
    return {"items": rows, "total": len(rows)}
