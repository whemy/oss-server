"""FastAPI 主应用入口"""

from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__ as fallback_version
from app.config import settings
from app.database import database
from app.exceptions import BusinessException, ErrorCode
from app.routers import health_router
from app.utils.session import close_redis, init_redis

try:
    APP_VERSION = version("oss-server")
except PackageNotFoundError:
    APP_VERSION = fallback_version


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # 启动时执行
    await database.connect()
    await init_redis()
    print(f"数据库连接成功: {settings.database_url}")
    print(f"Redis 连接成功: {settings.redis_url}")

    yield

    # 关闭时执行
    await database.disconnect()
    await close_redis()
    print("应用已关闭")


# 创建 FastAPI 应用
app = FastAPI(
    title="Oss 服务",
    description="OSS 文件管理服务",
    version=APP_VERSION,
    lifespan=lifespan
)

# CORS 配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # 前端开发服务器地址
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# 全局异常处理
@app.exception_handler(BusinessException)
async def business_exception_handler(request: Request, exc: BusinessException):
    """业务异常处理"""
    return JSONResponse(
        status_code=200,
        content={
            "code": exc.error_code.code,
            "data": None,
            "message": exc.message
        }
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """全局异常处理"""
    print(f"未处理的异常: {exc}")
    return JSONResponse(
        status_code=200,
        content={
            "code": ErrorCode.SYSTEM_ERROR.code,
            "data": None,
            "message": f"系统内部异常: {str(exc)}"
        }
    )


# 注册路由
app.include_router(health_router, prefix="/api")


@app.get("/")
async def root():
    """根路径"""
    return {
        "message": "OSS 文件管理服务",
        "version": APP_VERSION,
        "docs": "/docs"
    }


def main():
    """启动服务（host/port 从 .env 配置读取）"""
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.server_host,
        port=settings.server_port,
        reload=True
    )


if __name__ == "__main__":
    main()
