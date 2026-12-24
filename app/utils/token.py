"""Token 校验工具（JWT）"""

import hashlib
import json
from typing import Optional

import jwt
from fastapi import Header, Query

from app.config import settings
from app.exceptions import BusinessException, ErrorCode


def extract_token(
    authorization: Optional[str] = None,
    token: Optional[str] = None,
) -> str:
    """从 Header 或 URL 参数中拿到 Token。

    优先取 ``Authorization: Bearer <token>``，其次取 ``?token=``。
    """
    if authorization and authorization.startswith("Bearer "):
        return authorization.split(" ")[1]
    if token:
        return token
    raise BusinessException(ErrorCode.NOT_LOGIN_ERROR, "缺少 Token，请先登录获取")


def verify_token(
    authorization: Optional[str] = Header(None),
    token: Optional[str] = Query(..., description="由8566服务提供的token值"),
) -> dict:
    """校验 Token，可作为接口依赖，也可在业务方法中直接调用。"""
    actual_token = extract_token(authorization, token)

    try:
        # 签名不对、过期都会在这里报错
        return jwt.decode(
            actual_token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.ExpiredSignatureError:
        raise BusinessException(ErrorCode.NOT_LOGIN_ERROR, "Token 已过期，请重新登录")
    except jwt.InvalidTokenError:
        raise BusinessException(ErrorCode.NO_AUTH_ERROR, "无效的 Token")


def get_creator(payload: dict) -> str:
    """从 JWT payload 提取稳定的创建者标识，用于分享链接的创建者校验。

    优先取常见的用户标识字段；都没有时用 payload 指纹兜底，保证同一用户
    （同一份 token 内容）得到相同标识。
    """
    for key in ("sub", "user_id", "user", "username", "id"):
        value = payload.get(key)
        if value is not None and value != "":
            return str(value)
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]
