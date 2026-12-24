"""API 路由"""

from app.routers.file import router as file_router
from app.routers.health import router as health_router
from app.routers.share import router as share_router

__all__ = [
    "file_router",
    "health_router",
    "share_router",
]
