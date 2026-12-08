"""业务路由汇总：发布存档子系统优先注册，避免 /api/archive 被 /api/{module} 吞掉；
所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import archive, resource, cross_ref

ROUTERS = [archive, resource, cross_ref]
