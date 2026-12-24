"""配置管理"""

from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 获取项目根目录
BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"

class Settings(BaseSettings):
    """应用配置"""

    # 服务器配置（由 .env 的 SERVER_PORT 提供；docker-compose 也通过 env_file 注入同名变量）
    server_port: int
    server_host: str = "0.0.0.0"

    # 运行环境：dev 时允许通过 dev_bypass_auth 开关跳过文件鉴权
    app_env: str
    dev_bypass_auth: bool

    # 业务时区（由 docker-compose 的 TZ 注入，默认东八区）
    tz: str = Field(default="Asia/Shanghai", alias="TZ")

    @property
    def local_tz(self) -> ZoneInfo:
        """当前配置的时区对象"""
        return ZoneInfo(self.tz)

    # 数据库配置
    db_host: str
    db_port: int = 3306
    db_name: str
    db_user: str
    db_password: str

    # Redis 配置
    redis_host: str
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str = ""

    # Session 配置
    session_secret_key: str
    session_max_age: int = 2592000  # 30 天

    # JWT 配置（Token 校验密钥，必须与签发方一致）
    jwt_secret_key: str
    jwt_algorithm: str

    # 分享链接签名配置（独立于 JWT，用 HMAC 对单文件授权）
    share_secret_key: str = "change_me_share_secret_key_in_production"
    share_default_expire: int = 3600  # 分享链接默认有效期（秒）

    # 短链配置（方案A：Redis 映射，/share/<id>）
    share_id_length: int = 16       # 短链 ID 长度（base62：大小写字母+数字）
    share_ttl_buffer: int = 300     # Redis key 的 TTL 比逻辑过期时间多留的秒数

    # MinIO 配置（Docker 内容器互通地址，9000 端口无需对外暴露）
    minio_endpoint: str
    minio_access_key: str
    minio_secret_key: str
    minio_region: str

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )

    @property
    def database_url(self) -> str:
        """获取数据库连接 URL"""
        return f"mysql+pymysql://{self.db_user}:{self.db_password}@{self.db_host}:{self.db_port}/{self.db_name}?charset=utf8mb4"

    @property
    def redis_url(self) -> str:
        """获取 Redis 连接 URL"""
        if self.redis_password:
            return f"redis://:{self.redis_password}@{self.redis_host}:{self.redis_port}/{self.redis_db}"
        return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"

settings = Settings()
