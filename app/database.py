"""数据库连接管理"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Index,
    SmallInteger,
    String,
    create_engine,
    func,
)
from sqlalchemy.orm import declarative_base, sessionmaker
from databases import Database

from app.config import settings

# SQLAlchemy 同步引擎（用于建表等操作）
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_recycle=3600,
    echo=False
)

# 会话工厂
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# ORM 模型基类
Base = declarative_base()


class ShareLink(Base):
    """短链分享记录：MySQL 为唯一数据源，Redis 仅作访问缓存"""

    __tablename__ = "share_link"

    share_id = Column(String(32), primary_key=True)
    creator = Column(String(64), nullable=False)
    bucket_name = Column(String(128), nullable=False)
    object_name = Column(String(512), nullable=False)
    expires = Column(BigInteger, nullable=False)
    download = Column(Boolean, nullable=False, server_default="0")
    status = Column(
        SmallInteger, nullable=False, server_default="0", comment="0=有效 1=已撤销"
    )
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("ix_share_link_creator_created", "creator", "created_at"),
        Index("ix_share_link_expires", "expires"),
    )


def init_db() -> None:
    """创建业务表（幂等，已存在的表不会重建）"""
    Base.metadata.create_all(bind=engine)


# databases 异步数据库（用于 FastAPI 异步查询）
database = Database(settings.database_url.replace("+pymysql", ""))


async def get_db():
    """获取数据库连接（依赖注入）"""
    yield database
