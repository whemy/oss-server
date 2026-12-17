# ========================================
# FastAPI 基础模板 - 运行镜像
# 基于本地构建好的 wheel 安装，构建上下文只需包含 dist/*.whl
# 构建：docker compose build
# ========================================
FROM python:3.13-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SERVER_HOST=0.0.0.0 \
    SERVER_PORT=8568

# 健康检查依赖 curl
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 只安装本地构建的 wheel，不拷贝源码，也不把 .env 打进镜像
COPY dist/*.whl /tmp/
RUN pip install --no-cache-dir /tmp/*.whl && rm -rf /tmp/*.whl

EXPOSE 8568

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
  CMD curl -fsS "http://localhost:${SERVER_PORT}/api/health" || exit 1

CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host ${SERVER_HOST} --port ${SERVER_PORT}"]
