"""业务路由汇总：通用资源路由 + 分餐放行核验专用路由。"""
from __future__ import annotations

from app.routers import meal_release, resource

ROUTERS = [meal_release, resource]
