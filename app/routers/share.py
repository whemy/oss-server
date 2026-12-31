"""分享短链接口

- ``GET /share/{share_id}``：免登录访问短链（按创建时的预览/下载标记返回）。
- ``POST /api/share/short``：登录用户生成短链。
- ``GET /api/share/list``：分页查询当前用户的分享列表与总数。
- ``GET /api/share/{share_id}``：查询单条分享详情。
- ``PATCH /api/share/{share_id}``：续期或切换预览/下载标记。
- ``DELETE /api/share/{share_id}``：创建者撤销短链。
- ``DELETE /api/share/batch``：创建者批量撤销短链。
"""

from typing import Literal, Optional

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import StreamingResponse

from app.config import settings
from app.schemas.common import BaseResponse
from app.services import (
    create_short_link as create_short_link_service,
    get_short_link as get_short_link_service,
    list_short_links as list_short_links_service,
    open_short_link as open_short_link_service,
    revoke_short_link as revoke_short_link_service,
    revoke_short_links_batch as revoke_short_links_batch_service,
    update_short_link as update_short_link_service,
)
from app.utils.token import verify_token

router = APIRouter(tags=["分享短链"])


@router.get("/share/{share_id}")
async def access_short_link(share_id: str):
    """通过短链访问文件（免登录）。"""
    file, download = await open_short_link_service(share_id)
    disposition = "attachment" if download else "inline"
    media_type = "application/octet-stream" if download else file.content_type
    return StreamingResponse(
        file.stream,
        media_type=media_type,
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{file.filename}"
        },
    )


@router.post("/api/share/short", response_model=BaseResponse[dict])
async def create_short_link(
    request: Request,
    bucket_name: str = Query(..., description="存储桶名"),
    object_name: str = Query(..., description="对象名"),
    expires_in: int = Query(
        default=settings.share_default_expire, gt=0, description="有效期（秒）"
    ),
    download: bool = Query(False, description="True=下载链接，False=预览链接"),
    payload: dict = Depends(verify_token),
):
    """生成短链（需登录 Token 调用）。"""
    result = await create_short_link_service(
        payload,
        bucket_name,
        object_name,
        expires_in,
        download=download,
        base_url=str(request.base_url),
    )
    return BaseResponse.success(data=result)


@router.get("/api/share/list", response_model=BaseResponse[dict])
async def list_short_links(
    request: Request,
    status: Literal["all", "active", "expired", "revoked"] = Query(
        default="all", description="按状态筛选"
    ),
    current: int = Query(default=1, ge=1, description="当前页码"),
    page_size: int = Query(default=10, ge=1, le=100, alias="pageSize", description="每页大小"),
    payload: dict = Depends(verify_token),
):
    """分页查询当前用户的分享列表及总数（需登录 Token 调用）。"""
    result = await list_short_links_service(
        payload,
        status=status,
        current=current,
        page_size=page_size,
        base_url=str(request.base_url),
    )
    return BaseResponse.success(data=result)


@router.delete("/api/share/batch", response_model=BaseResponse[dict])
async def revoke_short_links_batch(
    share_ids: str = Body(
        ..., embed=True, description="要撤销的短链 ID，多个用逗号隔开"
    ),
    payload: dict = Depends(verify_token),
):
    """批量撤销短链（仅创建者可撤销，需登录 Token 调用）。"""
    result = await revoke_short_links_batch_service(share_ids, payload)
    return BaseResponse.success(data=result, message="已撤销")


@router.get("/api/share/{share_id}", response_model=BaseResponse[dict])
async def get_short_link(
    share_id: str,
    request: Request,
    payload: dict = Depends(verify_token),
):
    """查询单条分享详情（仅创建者，需登录 Token 调用）。"""
    result = await get_short_link_service(
        share_id, payload, base_url=str(request.base_url)
    )
    return BaseResponse.success(data=result)


@router.patch("/api/share/{share_id}", response_model=BaseResponse[dict])
async def update_short_link(
    share_id: str,
    request: Request,
    expires_in: Optional[int] = Query(default=None, gt=0, description="续期秒数（从现在起重新计算）"),
    download: Optional[bool] = Query(default=None, description="True=下载链接，False=预览链接"),
    payload: dict = Depends(verify_token),
):
    """修改分享链接：续期或切换预览/下载标记（仅创建者）。"""
    result = await update_short_link_service(
        share_id,
        payload,
        expires_in=expires_in,
        download=download,
        base_url=str(request.base_url),
    )
    return BaseResponse.success(data=result)


@router.delete("/api/share/{share_id}", response_model=BaseResponse[dict])
async def revoke_short_link(
    share_id: str,
    payload: dict = Depends(verify_token),
):
    """撤销短链（仅创建者可撤销，需登录 Token 调用）。"""
    await revoke_short_link_service(share_id, payload)
    return BaseResponse.success(data=None, message="已撤销")
