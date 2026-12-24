"""Session 管理工具（基于 Redis）"""

import json
from typing import Optional

import redis.asyncio as redis

from app.config import settings

# Redis 连接池
redis_client: Optional[redis.Redis] = None


async def init_redis():
    """初始化 Redis 连接"""
    global redis_client
    redis_client = redis.from_url(
        settings.redis_url,
        encoding="utf-8",
        decode_responses=True
    )


async def close_redis():
    """关闭 Redis 连接"""
    global redis_client
    if redis_client:
        await redis_client.close()


def get_redis_client() -> Optional[redis.Redis]:
    """获取 Redis 客户端（供分享短链等模块复用同一连接池）"""
    return redis_client


def _get_session_key(session_id: str) -> str:
    """获取 Session Key"""
    return f"session:{session_id}"


async def get_session(session_id: str) -> Optional[dict]:
    """获取 Session 数据"""
    if not redis_client:
        return None

    data = await redis_client.get(_get_session_key(session_id))
    if data:
        return json.loads(data)
    return None


async def set_session(session_id: str, data: dict, expire: Optional[int] = None):
    """设置 Session 数据"""
    if not redis_client:
        return

    await redis_client.setex(
        _get_session_key(session_id),
        expire or settings.session_max_age,
        json.dumps(data)
    )


async def remove_session(session_id: str):
    """删除 Session"""
    if not redis_client:
        return

    await redis_client.delete(_get_session_key(session_id))
