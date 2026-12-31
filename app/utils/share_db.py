"""短链分享记录的数据库访问（MySQL 为唯一数据源）

Redis 只缓存访问短链所需的映射；列表、数量、详情、改删一律查本模块，
保证管理端看到的始终是数据库里的最新状态。
"""

from typing import Any, Optional

from app.database import database
from app.utils.share import now_local_datetime, now_local_ms

_STATUS_WHERE = {
    "active": "status = 0 AND expires >= :now",
    "expired": "status = 0 AND expires < :now",
    "revoked": "status = 1",
}


def _filter_sql(creator: str, status: str) -> tuple[str, dict[str, Any]]:
    """构造按创建者、状态过滤的 WHERE 子句与参数。"""
    params: dict[str, Any] = {"creator": creator}
    clauses = ["creator = :creator"]
    if status in _STATUS_WHERE:
        clauses.append(f"({_STATUS_WHERE[status]})")
        if status in ("active", "expired"):
            params["now"] = now_local_ms()
    return " AND ".join(clauses), params


async def insert_share(data: dict) -> None:
    """插入分享记录；share_id 冲突时抛出 pymysql.err.IntegrityError。

    显式写入全部 NOT NULL 列，不依赖表上的 DEFAULT，
    避免严格模式下已有表缺默认值时报 1364（Field doesn't have a default value）。
    """
    now = now_local_datetime()
    await database.execute(
        """
        INSERT INTO share_link
            (share_id, creator, bucket_name, object_name, expires, download,
             status, created_at, updated_at)
        VALUES
            (:share_id, :creator, :bucket_name, :object_name, :expires, :download,
             0, :created_at, :updated_at)
        """,
        {**data, "created_at": now, "updated_at": now},
    )


async def get_share_row(share_id: str) -> Optional[dict]:
    """按 share_id 查询记录，不存在返回 None。"""
    row = await database.fetch_one(
        "SELECT * FROM share_link WHERE share_id = :share_id",
        {"share_id": share_id},
    )
    return dict(row) if row else None


async def list_share_rows(
    creator: str, status: str, offset: int, limit: int
) -> list[dict]:
    """分页查询某个创建者的分享记录。"""
    where, params = _filter_sql(creator, status)
    params.update({"offset": offset, "limit": limit})
    rows = await database.fetch_all(
        f"SELECT * FROM share_link WHERE {where} "
        "ORDER BY created_at DESC, share_id DESC LIMIT :limit OFFSET :offset",
        params,
    )
    return [dict(row) for row in rows]


async def get_share_rows_by_ids(share_ids: list[str]) -> list[dict]:
    """按 share_id 批量查询记录，用于批量撤销前的归属与状态校验。"""
    placeholders = ", ".join(f":sid_{i}" for i in range(len(share_ids)))
    params = {f"sid_{i}": sid for i, sid in enumerate(share_ids)}
    rows = await database.fetch_all(
        "SELECT share_id, creator, status FROM share_link "
        f"WHERE share_id IN ({placeholders})",
        params,
    )
    return [dict(row) for row in rows]


async def count_shares(creator: str, status: str) -> int:
    """统计某个创建者指定状态下的分享数量。"""
    where, params = _filter_sql(creator, status)
    return int(
        await database.fetch_val(
            f"SELECT COUNT(*) FROM share_link WHERE {where}", params
        )
    )


async def update_share_row(share_id: str, expires: int, download: bool) -> None:
    """更新过期时间与预览/下载标记。"""
    await database.execute(
        "UPDATE share_link SET expires = :expires, download = :download, "
        "updated_at = :updated_at WHERE share_id = :share_id",
        {
            "share_id": share_id,
            "expires": expires,
            "download": download,
            "updated_at": now_local_datetime(),
        },
    )


async def revoke_share_row(share_id: str, creator: str) -> None:
    """撤销短链（仅创建者本人）。"""
    await database.execute(
        "UPDATE share_link SET status = 1, updated_at = :updated_at "
        "WHERE share_id = :share_id AND creator = :creator",
        {"share_id": share_id, "creator": creator, "updated_at": now_local_datetime()},
    )


async def revoke_share_rows(share_ids: list[str], creator: str) -> None:
    """批量撤销短链（仅创建者本人、未撤销的记录）。"""
    placeholders = ", ".join(f":sid_{i}" for i in range(len(share_ids)))
    params = {f"sid_{i}": sid for i, sid in enumerate(share_ids)}
    params.update({"creator": creator, "updated_at": now_local_datetime()})
    await database.execute(
        "UPDATE share_link SET status = 1, updated_at = :updated_at "
        f"WHERE share_id IN ({placeholders}) AND creator = :creator AND status = 0",
        params,
    )
