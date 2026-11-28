"""业务路由汇总：通用资源路由 + 跨模块会展引擎 + 审核委托。"""
from __future__ import annotations

from app.routers.resource import router as resource_router
from app.routers.exhibition_routes import exhibition_router
from app.routers.delegation_routes import router as delegation_router

# 固定路径（exhibition/delegation）必须放在 /api/{module}/{entry_id} 动态路由之前注册。
ROUTERS = [exhibition_router, delegation_router, resource_router]
