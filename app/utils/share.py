"""分享链接签名工具（HMAC-SHA256）

签名只针对单个文件 + 过期时间，密钥独立于登录 JWT。
拥有签名链接的人可在有效期内访问该文件，无需登录 Token。
"""

import hashlib
import hmac
from datetime import datetime
from typing import Optional

from app.config import settings
from app.exceptions import BusinessException, ErrorCode

# 配置时区的本地时间起点（1970-01-01 00:00:00）
_LOCAL_EPOCH = datetime(1970, 1, 1)


def now_local_datetime() -> datetime:
    """返回配置时区的当前本地时间（可直接写入 MySQL DATETIME）。"""
    return datetime.now(settings.local_tz).replace(tzinfo=None)


def now_local_ms() -> int:
    """返回配置时区当前时间对应的毫秒数（以本地 1970-01-01 为起点）。"""
    return int((now_local_datetime() - _LOCAL_EPOCH).total_seconds() * 1000)


def _sign(bucket_name: str, object_name: str, expires: int) -> str:
    """对 bucket:object:expires 生成 HMAC 签名"""
    raw = f"{bucket_name}:{object_name}:{expires}".encode("utf-8")
    return hmac.new(
        settings.share_secret_key.encode("utf-8"),
        raw,
        hashlib.sha256,
    ).hexdigest()


def generate_signature(bucket_name: str, object_name: str, expires: int) -> str:
    """生成分享签名"""
    return _sign(bucket_name, object_name, expires)


def verify_share_signature(
    bucket_name: str,
    object_name: str,
    expires: Optional[int],
    signature: Optional[str],
) -> None:
    """校验分享签名，失败抛业务异常。"""
    if expires is None or not signature:
        raise BusinessException(ErrorCode.NO_AUTH_ERROR, "缺少分享签名参数")
    if expires < int(datetime.now(settings.local_tz).timestamp()):
        raise BusinessException(ErrorCode.SHARE_EXPIRED_ERROR)
    expected = _sign(bucket_name, object_name, expires)
    if not hmac.compare_digest(expected, signature):
        raise BusinessException(ErrorCode.NO_AUTH_ERROR, "无效的分享签名")
