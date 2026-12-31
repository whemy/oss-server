"""文件业务：从 MinIO 读取对象并返回流式数据"""

import logging
import mimetypes
import urllib.parse
from dataclasses import dataclass
from datetime import datetime
from typing import Iterator, Optional

import boto3
from botocore.client import Config
from pymysql.err import IntegrityError

from app.config import settings
from app.exceptions import BusinessException, ErrorCode
from app.utils.share import generate_signature, now_local_ms, verify_share_signature
from app.utils.share_db import (
    count_shares,
    get_share_row,
    get_share_rows_by_ids,
    insert_share,
    list_share_rows,
    revoke_share_row,
    revoke_share_rows,
    update_share_row,
)
from app.utils.share_store import (
    delete_share,
    delete_shares,
    generate_share_id,
    get_share,
    set_share,
)
from app.utils.token import get_creator, verify_token

logger = logging.getLogger("oss-proxy")

# 生成 share_id 时遇到主键冲突的最大重试次数
_SHARE_ID_RETRY = 5

# MinIO 客户端：endpoint_url 使用容器内部网络地址，端口无需对外暴露
s3 = boto3.client(
    "s3",
    endpoint_url=settings.minio_endpoint,
    aws_access_key_id=settings.minio_access_key,
    aws_secret_access_key=settings.minio_secret_key,
    config=Config(signature_version="s3v4"),
    region_name=settings.minio_region,
)


@dataclass
class FileStream:
    """文件流及构建响应所需的元信息"""

    stream: Iterator[bytes]
    content_type: str
    filename: str  # 已做 URL 编码，可直接用于 Content-Disposition


def _open_file(bucket_name: str, object_name: str) -> FileStream:
    """读取对象，返回流式数据、媒体类型和文件名"""
    try:
        response = s3.get_object(Bucket=bucket_name, Key=object_name)
    except Exception as e:
        logger.error("读取文件失败 %s/%s: %s", bucket_name, object_name, e)
        raise BusinessException(ErrorCode.NOT_FOUND_ERROR, f"文件读取失败: {e}")

    def iterfile():
        yield from response["Body"].iter_chunks(chunk_size=32 * 1024)

    filename = object_name.split("/")[-1]
    content_type, _ = mimetypes.guess_type(filename)
    if content_type is None:
        content_type = "application/octet-stream"
    safe_filename = urllib.parse.quote(filename)

    return FileStream(
        stream=iterfile(),
        content_type=content_type,
        filename=safe_filename,
    )


def _authorize(
    bucket_name: str,
    object_name: str,
    authorization: Optional[str],
    token: Optional[str],
    expires: Optional[int],
    signature: Optional[str],
) -> None:
    """鉴权：开发环境开关放行 > 分享签名 > 登录 Token。"""
    if settings.app_env == "dev" and settings.dev_bypass_auth:
        logger.warning("DEV_BYPASS_AUTH 免鉴权放行: %s/%s", bucket_name, object_name)
        return
    if signature or expires is not None:
        verify_share_signature(bucket_name, object_name, expires, signature)
    else:
        verify_token(authorization, token)


def preview_file(
    bucket_name: str,
    object_name: str,
    authorization: Optional[str] = None,
    token: Optional[str] = None,
    expires: Optional[int] = None,
    signature: Optional[str] = None,
) -> FileStream:
    """预览业务：鉴权通过后返回文件流"""
    _authorize(bucket_name, object_name, authorization, token, expires, signature)
    return _open_file(bucket_name, object_name)


def download_file(
    bucket_name: str,
    object_name: str,
    authorization: Optional[str] = None,
    token: Optional[str] = None,
    expires: Optional[int] = None,
    signature: Optional[str] = None,
) -> FileStream:
    """下载业务：鉴权通过后返回文件流"""
    _authorize(bucket_name, object_name, authorization, token, expires, signature)
    return _open_file(bucket_name, object_name)


def create_share_url(
    bucket_name: str,
    object_name: str,
    expires_in: int,
    download: bool = False,
    base_url: str = "",
) -> dict:
    """
    生成带签名的分享链接（无需登录即可在有效期内访问）。
    返回 ``url`` 与 ``expires``（过期时间戳，秒）。
    """
    expires = int(datetime.now(settings.local_tz).timestamp()) + expires_in
    signature = generate_signature(bucket_name, object_name, expires)
    quoted_object = urllib.parse.quote(object_name, safe="/")
    endpoint = "download" if download else "file"
    path = f"/api/{endpoint}/{bucket_name}/{quoted_object}"
    url = f"{base_url.rstrip('/')}{path}?expires={expires}&signature={signature}"
    return {"url": url, "expires": expires}


def _cache_data(row: dict) -> dict:
    """从数据库记录提取短链访问缓存所需字段。"""
    return {
        "bucket_name": row["bucket_name"],
        "object_name": row["object_name"],
        "expires": int(row["expires"]),
        "download": bool(row["download"]),
        "creator": row["creator"],
    }


def _share_item(row: dict, base_url: str, now: int) -> dict:
    """将数据库记录转换为管理端展示的分享信息。"""
    expired = int(row["expires"]) < now
    status = "revoked" if int(row["status"]) != 0 else ("expired" if expired else "active")
    return {
        "share_id": row["share_id"],
        "url": f"{base_url.rstrip('/')}/share/{row['share_id']}",
        "bucket_name": row["bucket_name"],
        "object_name": row["object_name"],
        "expires": int(row["expires"]),
        "download": bool(row["download"]),
        "status": status,
        "created_at": str(row["created_at"]),
    }


async def create_short_link(
    payload: dict,
    bucket_name: str,
    object_name: str,
    expires_in: int,
    download: bool = False,
    base_url: str = "",
) -> dict:
    """生成短链 ``/share/<id>``（需登录调用），记录入库并写入 Redis 缓存。

    MySQL 为唯一数据源：先写库保证 share_id 唯一与记录持久化，再写缓存加速访问；
    缓存写入失败不影响短链可用性（访问时会回源数据库并回填）。
    """
    expires = now_local_ms() + expires_in * 1000
    creator = get_creator(payload)
    data = {
        "creator": creator,
        "bucket_name": bucket_name,
        "object_name": object_name,
        "expires": expires,
        "download": download,
    }

    # 主键冲突时重新生成 share_id，替代原来 SET NX 的碰撞重试
    for _ in range(_SHARE_ID_RETRY):
        share_id = generate_share_id()
        try:
            await insert_share({"share_id": share_id, **data})
            break
        except IntegrityError:
            continue
    else:
        raise BusinessException(ErrorCode.OPERATION_ERROR, "生成分享链接失败，请稍后重试")

    if not await set_share(share_id, data, expires_in + settings.share_ttl_buffer):
        logger.warning("Redis 缓存写入失败，短链仍可通过数据库访问: %s", share_id)

    url = f"{base_url.rstrip('/')}/share/{share_id}"
    return {
        "url": url,
        "share_id": share_id,
        "expires": expires,
        "download": download,
    }


async def list_short_links(
    payload: dict,
    status: str = "all",
    current: int = 1,
    page_size: int = 10,
    base_url: str = "",
) -> dict:
    """分页查询当前用户的分享列表及总数（以 MySQL 为准）。"""
    creator = get_creator(payload)
    total = await count_shares(creator, status)
    rows = await list_share_rows(creator, status, (current - 1) * page_size, page_size)
    now = now_local_ms()
    return {
        "total": total,
        "current": current,
        "page_size": page_size,
        "list": [_share_item(row, base_url, now) for row in rows],
    }


async def get_short_link(share_id: str, payload: dict, base_url: str = "") -> dict:
    """查询单条分享详情（仅创建者）。"""
    row = await get_share_row(share_id)
    if row is None:
        raise BusinessException(ErrorCode.SHARE_NOT_FOUND_ERROR)
    if row["creator"] != get_creator(payload):
        raise BusinessException(ErrorCode.NO_AUTH_ERROR, "只有创建者才能查看该分享链接")
    return _share_item(row, base_url, now_local_ms())


async def update_short_link(
    share_id: str,
    payload: dict,
    expires_in: Optional[int] = None,
    download: Optional[bool] = None,
    base_url: str = "",
) -> dict:
    """修改未过期且未撤销的分享：续期或切换预览/下载标记，并同步 Redis 缓存。"""
    row = await get_share_row(share_id)
    if row is None:
        raise BusinessException(ErrorCode.SHARE_NOT_FOUND_ERROR)
    if row["creator"] != get_creator(payload):
        raise BusinessException(ErrorCode.NO_AUTH_ERROR, "只有创建者才能修改该分享链接")
    if int(row["status"]) != 0:
        raise BusinessException(ErrorCode.SHARE_NOT_FOUND_ERROR, "该分享链接已被撤销，无法修改")
    now = now_local_ms()
    if int(row["expires"]) < now:
        raise BusinessException(ErrorCode.SHARE_EXPIRED_ERROR, "分享链接已过期，请重新创建")

    new_expires = now + expires_in * 1000 if expires_in is not None else int(row["expires"])
    new_download = download if download is not None else bool(row["download"])
    await update_share_row(share_id, new_expires, new_download)

    updated = {**row, "expires": new_expires, "download": new_download}
    if not await set_share(
        share_id, _cache_data(updated), (new_expires - now) // 1000 + settings.share_ttl_buffer
    ):
        logger.warning("Redis 缓存更新失败: %s", share_id)
    return _share_item(updated, base_url, now)


async def open_short_link(share_id: str) -> tuple[FileStream, bool]:
    """打开短链：优先读 Redis 缓存，未命中回源 MySQL 并回填。

    免登录。Redis key 的 TTL 比逻辑过期晚，因此过期链接仍能命中映射，
    从而可区分"已过期"和"不存在/已撤销"。
    """
    data = await get_share(share_id)
    now = now_local_ms()
    if data is None:
        row = await get_share_row(share_id)
        if row is None or int(row["status"]) != 0:
            raise BusinessException(ErrorCode.SHARE_NOT_FOUND_ERROR)
        if int(row["expires"]) < now:
            raise BusinessException(ErrorCode.SHARE_EXPIRED_ERROR)
        data = _cache_data(row)
        await set_share(
            share_id, data, (int(row["expires"]) - now) // 1000 + settings.share_ttl_buffer
        )
    if int(data.get("expires", 0)) < now:
        raise BusinessException(ErrorCode.SHARE_EXPIRED_ERROR)
    return _open_file(data["bucket_name"], data["object_name"]), bool(data.get("download", False))


async def revoke_short_link(share_id: str, payload: dict) -> None:
    """撤销短链：仅创建者本人可撤销，数据库置位并清除 Redis 缓存。"""
    creator = get_creator(payload)
    row = await get_share_row(share_id)
    if row is None:
        raise BusinessException(ErrorCode.SHARE_NOT_FOUND_ERROR)
    if row["creator"] != creator:
        raise BusinessException(ErrorCode.NO_AUTH_ERROR, "只有创建者才能撤销该分享链接")
    if int(row["status"]) != 0:
        raise BusinessException(ErrorCode.SHARE_NOT_FOUND_ERROR, "该分享链接已被撤销")
    await revoke_share_row(share_id, creator)
    await delete_share(share_id)


async def revoke_short_links_batch(share_ids: str, payload: dict) -> dict:
    """批量撤销当前用户创建的短链，并清除对应的 Redis 缓存。

    ``share_ids`` 为逗号分隔的 ID 字符串，内部拆分为列表处理；不存在的、
    不属于当前用户或已撤销的 ID 列入 skipped，不影响其余记录撤销。
    """
    creator = get_creator(payload)
    unique_ids = list(dict.fromkeys(s.strip() for s in share_ids.split(",") if s.strip()))
    if not unique_ids:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "share_ids 不能为空")
    if len(unique_ids) > 100:
        raise BusinessException(ErrorCode.PARAMS_ERROR, "单次最多撤销 100 条分享链接")

    rows = await get_share_rows_by_ids(unique_ids)
    row_map = {row["share_id"]: row for row in rows}
    revoked: list[str] = []
    skipped: list[str] = []
    for share_id in unique_ids:
        row = row_map.get(share_id)
        if row is None or row["creator"] != creator or int(row["status"]) != 0:
            skipped.append(share_id)
        else:
            revoked.append(share_id)

    if revoked:
        await revoke_share_rows(revoked, creator)
        await delete_shares(revoked)
    return {"revoked": revoked, "skipped": skipped, "count": len(revoked)}
