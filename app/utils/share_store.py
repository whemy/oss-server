"""短链映射缓存（基于 Redis）

短链 ID 为大小写字母 + 数字组成的随机串，本身不携带文件信息；
文件信息以 JSON 存在 Redis 的 ``share:<id>`` key 中，配合 TTL 自动过期。
记录本身以 MySQL（share_link 表）为准，本模块仅用于访问短链时加速；
缓存未命中时回源数据库并回填。
"""

import json
import secrets
import string
from typing import Optional

from app.config import settings
from app.utils.session import get_redis_client

# 62 个字符：大小写字母 + 数字
_ALPHABET = string.ascii_letters + string.digits
_KEY_PREFIX = "share:"


def generate_share_id() -> str:
    """生成大小写字母 + 数字的短链 ID，长度16位"""
    return "".join(secrets.choice(_ALPHABET) for _ in range(settings.share_id_length))


def _share_key(share_id: str) -> str:
    return f"{_KEY_PREFIX}{share_id}"


async def set_share(share_id: str, data: dict, ttl: int) -> bool:
    """写入/覆盖指定 share_id 的映射并设置 TTL；Redis 不可用时返回 False。

    ``ttl`` 应略大于逻辑过期时间（见 config.share_ttl_buffer）。
    """
    client = get_redis_client()
    if client is None:
        return False
    return bool(await client.set(_share_key(share_id), json.dumps(data), ex=ttl))


async def get_share(share_id: str) -> Optional[dict]:
    """读取映射，不存在返回 None"""
    client = get_redis_client()
    if client is None:
        return None
    raw = await client.get(_share_key(share_id))
    return json.loads(raw) if raw else None


async def delete_share(share_id: str) -> bool:
    """删除映射（撤销），返回是否删除成功"""
    client = get_redis_client()
    if client is None:
        return False
    return bool(await client.delete(_share_key(share_id)))


async def delete_shares(share_ids: list[str]) -> bool:
    """批量删除映射（撤销），返回是否删除成功"""
    client = get_redis_client()
    if client is None:
        return False
    return bool(await client.delete(*[_share_key(share_id) for share_id in share_ids]))
