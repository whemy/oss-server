"""文件预览/下载接口"""

from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse

from app.config import settings
from app.schemas.common import BaseResponse
from app.services import (
    create_share_url as create_share_url_service,
    download_file as download_file_service,
    preview_file as preview_file_service,
)
from app.utils.token import verify_token

router = APIRouter(tags=["文件"])


@router.get("/file/{bucket_name}/{object_name:path}")
async def preview_file(
    bucket_name: str,
    object_name: str,
    authorization: Optional[str] = Header(None),
    token: Optional[str] = Query(None),
    expires: Optional[int] = Query(None, description="分享链接过期时间戳（秒）"),
    signature: Optional[str] = Query(None, description="分享签名"),
):
    """在线预览文件（inline）。带签名参数时免登录，否则需带 Token。"""
    file = preview_file_service(
        bucket_name, object_name, authorization, token, expires, signature
    )
    return StreamingResponse(
        file.stream,
        media_type=file.content_type,
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{file.filename}"},
    )


@router.get("/download/{bucket_name}/{object_name:path}")
async def download_file(
    bucket_name: str,
    object_name: str,
    authorization: Optional[str] = Header(None),
    token: Optional[str] = Query(None),
    expires: Optional[int] = Query(None, description="分享链接过期时间戳（秒）"),
    signature: Optional[str] = Query(None, description="分享签名"),
):
    """下载文件（attachment）。带签名参数时免登录，否则需带 Token。"""
    file = download_file_service(
        bucket_name, object_name, authorization, token, expires, signature
    )
    return StreamingResponse(
        file.stream,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{file.filename}"},
    )


@router.post("/share", response_model=BaseResponse[dict])
async def create_share_link(
    request: Request,
    bucket_name: str = Query(..., description="存储桶名"),
    object_name: str = Query(..., description="对象名"),
    expires_in: int = Query(
        default=settings.share_default_expire, gt=0, description="有效期（秒）"
    ),
    download: bool = Query(False, description="True=下载链接，False=预览链接"),
    _=Depends(verify_token),
):
    """生成免登录的分享链接（需登录 Token 调用）。"""
    result = create_share_url_service(
        bucket_name,
        object_name,
        expires_in,
        download=download,
        base_url=str(request.base_url),
    )
    return BaseResponse.success(data=result)
