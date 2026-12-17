#!/usr/bin/env bash

# oss-server 一键发版脚本：同步版本号到代码、pyproject、Compose 镜像和 .env，构建 wheel，并可选上传/重启远程服务。

set -euo pipefail

VERSION=""
GLOBAL_ENV_FILE=""
SSH_TARGET="${RELEASE_SSH_TARGET:-}"
REMOTE_DIR="${RELEASE_REMOTE_DIR:-/opt/stack/oss-server}"
GLOBAL_COMPOSE_DIR="${RELEASE_GLOBAL_COMPOSE_DIR:-/opt/stack}"
REMOTE_GLOBAL_ENV_FILE="${RELEASE_GLOBAL_ENV_FILE:-}"
UPLOAD=0
RESTART_REMOTE=0
UV_BIN="${UV_BIN:-}"

usage() {
  cat <<'EOF'
用法：
  ./scripts/release.sh <版本号> [选项]

示例：
  ./scripts/release.sh 0.0.5
  ./scripts/release.sh 0.0.5 --global-env-file ../.env
  ./scripts/release.sh 0.0.5 --ssh-target user@server --upload \
    --restart-remote

说明：
  版本号会同步到以下位置：
    app/__init__.py         包版本
    pyproject.toml          project.version
    docker-compose.yml      image 镜像标签
    .env                    APP_VERSION
    --global-env-file       可选的本地全局 .env
    远程全局 .env           上传时默认 $GLOBAL_COMPOSE_DIR/.env

选项：
  --global-env-file PATH          额外同步的本地全局 .env 路径
  --ssh-target TARGET             SSH 目标，例如 user@server
  --remote-dir PATH               远程项目目录，默认 /opt/stack/oss-server
  --remote-global-env-file PATH   远程全局 .env 路径，默认 <全局 compose 目录>/.env
  --global-compose-dir PATH       远程全局 compose 目录，默认 /opt/stack
  --upload                        上传配置文件和 wheel
  --restart-remote                上传后只重建 oss-server，不重启 mysql/redis
  -h, --help                      显示帮助

环境变量：
  RELEASE_SSH_TARGET
  RELEASE_REMOTE_DIR
  RELEASE_GLOBAL_ENV_FILE
  RELEASE_GLOBAL_COMPOSE_DIR
  UV_BIN
EOF
}

die() {
  echo "错误：$*" >&2
  exit 1
}

shell_quote() {
  printf "'%s'" "${1//\'/\'\\\'\'}"
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || die "未找到命令：$1"
}

resolve_uv() {
  if [ -n "$UV_BIN" ]; then
    [ -x "$UV_BIN" ] || die "uv 不可执行：$UV_BIN"
    return
  fi

  if command -v uv >/dev/null 2>&1; then
    UV_BIN="$(command -v uv)"
  elif [ -x "$HOME/.local/bin/uv" ]; then
    UV_BIN="$HOME/.local/bin/uv"
  else
    die "未找到命令：uv。请安装 uv，或设置 UV_BIN=/path/to/uv。"
  fi
}

rewrite_file() {
  local path="$1"
  local tmp

  tmp="$(mktemp)"
  cat > "$tmp"
  cat "$tmp" > "$path"
  rm -f "$tmp"
}

set_app_version() {
  local path="$1"
  local value="$2"

  [ -f "$path" ] || die "找不到版本文件：$path"
  grep -qE '^__version__[[:space:]]*=' "$path" || die "版本文件中没有 __version__：$path"

  rewrite_file "$path" <<EOF
$(awk -v v="$value" '
  /^__version__[[:space:]]*=/ {
    print "__version__ = \"" v "\""
    next
  }
  { print }
' "$path")
EOF
}

set_pyproject_version() {
  local path="$1"
  local value="$2"

  [ -f "$path" ] || die "找不到 pyproject.toml：$path"
  grep -qE '^version[[:space:]]*=' "$path" || die "pyproject.toml 中没有 version：$path"

  rewrite_file "$path" <<EOF
$(awk -v v="$value" '
  /^version[[:space:]]*=/ {
    print "version = \"" v "\""
    next
  }
  { print }
' "$path")
EOF
}

set_compose_image_version() {
  local path="$1"
  local value="$2"

  [ -f "$path" ] || die "找不到 Compose 文件：$path"
  grep -qE '^[[:space:]]*image:[[:space:]]*oss-server:' "$path" || die "Compose 中没有 oss-server 镜像配置：$path"

  rewrite_file "$path" <<EOF
$(awk -v v="$value" '
  /^[[:space:]]*image:[[:space:]]*oss-server:/ {
    match($0, /^[[:space:]]*/)
    print substr($0, RSTART, RLENGTH) "image: oss-server:" v
    next
  }
  { print }
' "$path")
EOF
}

set_env_version() {
  local path="$1"
  local value="$2"

  if [ -f "$path" ]; then
    rewrite_file "$path" <<EOF
$(awk -v v="$value" '
  /^[[:space:]]*APP_VERSION=/ {
    print "APP_VERSION=" v
    next
  }
  { print }
' "$path")
EOF
    if ! grep -qE '^[[:space:]]*APP_VERSION=' "$path"; then
      printf '\n# 应用版本（由 scripts/release.sh 自动维护）\nAPP_VERSION=%s\n' "$value" >> "$path"
    fi
  else
    printf '# 应用版本（由 scripts/release.sh 自动维护）\nAPP_VERSION=%s\n' "$value" > "$path"
  fi
}

update_remote_env_version() {
  local remote_path
  local remote_version

  remote_path="$(shell_quote "$REMOTE_GLOBAL_ENV_FILE")"
  remote_version="$(shell_quote "$VERSION")"

  ssh "$SSH_TARGET" "
    if [ -f $remote_path ]; then
      if grep -qE '^[[:space:]]*APP_VERSION=' $remote_path; then
        awk -v v=$remote_version '/^[[:space:]]*APP_VERSION=/ { print \"APP_VERSION=\" v; next } { print }' $remote_path > $remote_path.tmp
        cat $remote_path.tmp > $remote_path
        rm -f $remote_path.tmp
      else
        printf '\n# 应用版本（由 scripts/release.sh 自动维护）\nAPP_VERSION=%s\n' $remote_version >> $remote_path
      fi
    else
      printf '# 应用版本（由 scripts/release.sh 自动维护）\nAPP_VERSION=%s\n' $remote_version > $remote_path
    fi
  "
}

verify_version_synced() {
  grep -q "__version__ = \"$VERSION\"" "$APP_INIT_FILE" || die "app/__init__.py 版本同步失败"
  grep -qE "^version = \"$VERSION\"$" "$PYPROJECT_FILE" || die "pyproject.toml version 同步失败"
  grep -q "image: oss-server:$VERSION" "$COMPOSE_FILE" || die "docker-compose.yml 镜像版本同步失败"
  grep -qE "^APP_VERSION=$VERSION$" "$LOCAL_ENV_FILE" || die ".env 版本同步失败"
  if [ -n "$GLOBAL_ENV_FILE" ]; then
    grep -qE "^APP_VERSION=$VERSION$" "$GLOBAL_ENV_FILE" || die "本地全局 .env 版本同步失败"
  fi
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --global-env-file)
      [ "$#" -ge 2 ] || die "--global-env-file 缺少值"
      GLOBAL_ENV_FILE="$2"
      shift 2
      ;;
    --ssh-target)
      [ "$#" -ge 2 ] || die "--ssh-target 缺少值"
      SSH_TARGET="$2"
      shift 2
      ;;
    --remote-dir)
      [ "$#" -ge 2 ] || die "--remote-dir 缺少值"
      REMOTE_DIR="$2"
      shift 2
      ;;
    --remote-global-env-file)
      [ "$#" -ge 2 ] || die "--remote-global-env-file 缺少值"
      REMOTE_GLOBAL_ENV_FILE="$2"
      shift 2
      ;;
    --global-compose-dir)
      [ "$#" -ge 2 ] || die "--global-compose-dir 缺少值"
      GLOBAL_COMPOSE_DIR="$2"
      shift 2
      ;;
    --upload)
      UPLOAD=1
      shift
      ;;
    --restart-remote)
      RESTART_REMOTE=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      die "未知参数：$1"
      ;;
    *)
      if [ -z "$VERSION" ]; then
        VERSION="$1"
        shift
      else
        die "多余参数：$1"
      fi
      ;;
  esac
done

if [ -z "$VERSION" ]; then
  read -r -p "请输入版本号，例如 0.0.1: " VERSION
  VERSION="${VERSION:-0.0.1}"
fi

if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  die "版本号格式不正确：$VERSION。请使用 x.y.z，例如 0.0.5。"
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
PROJECT_NAME="oss_server"
DIST_DIR="$PROJECT_ROOT/dist"
APP_INIT_FILE="$PROJECT_ROOT/app/__init__.py"
PYPROJECT_FILE="$PROJECT_ROOT/pyproject.toml"
COMPOSE_FILE="$PROJECT_ROOT/docker-compose.yml"
LOCAL_ENV_FILE="$PROJECT_ROOT/.env"
EXPECTED_WHEEL="$PROJECT_NAME-$VERSION-py3-none-any.whl"
WHEEL_PATH="$DIST_DIR/$EXPECTED_WHEEL"

cd "$PROJECT_ROOT"

echo "发版版本：$VERSION"
echo "项目目录：$PROJECT_ROOT"

set_app_version "$APP_INIT_FILE" "$VERSION"
set_pyproject_version "$PYPROJECT_FILE" "$VERSION"
set_compose_image_version "$COMPOSE_FILE" "$VERSION"
set_env_version "$LOCAL_ENV_FILE" "$VERSION"

if [ -n "$GLOBAL_ENV_FILE" ]; then
  set_env_version "$GLOBAL_ENV_FILE" "$VERSION"
  echo "已更新本地全局 .env：$GLOBAL_ENV_FILE"
fi

verify_version_synced

resolve_uv

rm -rf "$DIST_DIR"
mkdir -p "$DIST_DIR"

(
  export APP_VERSION="$VERSION"
  "$UV_BIN" build
)

[ -f "$WHEEL_PATH" ] || die "构建产物不存在：$WHEEL_PATH"

WHEEL_COUNT="$(find "$DIST_DIR" -maxdepth 1 -type f -name '*.whl' | wc -l | tr -d ' ')"
[ "$WHEEL_COUNT" -eq 1 ] || die "dist 目录中应该只有 1 个 wheel，实际找到 $WHEEL_COUNT 个。"

echo "已同步版本到："
echo "  $APP_INIT_FILE"
echo "  $PYPROJECT_FILE"
echo "  $COMPOSE_FILE"
echo "  $LOCAL_ENV_FILE"

if [ "$UPLOAD" -eq 1 ]; then
  [ -n "$SSH_TARGET" ] || die "使用 --upload 时必须提供 --ssh-target，或设置环境变量 RELEASE_SSH_TARGET。"
  require_command ssh
  require_command scp

  for required_file in Dockerfile docker-compose.yml .env .python-version; do
    [ -f "$PROJECT_ROOT/$required_file" ] || die "上传缺少文件：$required_file"
  done

  REMOTE_DIR="${REMOTE_DIR%/}"
  GLOBAL_COMPOSE_DIR="${GLOBAL_COMPOSE_DIR%/}"
  REMOTE_DIR_QUOTED="$(shell_quote "$REMOTE_DIR")"
  GLOBAL_COMPOSE_DIR_QUOTED="$(shell_quote "$GLOBAL_COMPOSE_DIR")"

  if [ -z "$REMOTE_GLOBAL_ENV_FILE" ]; then
    REMOTE_GLOBAL_ENV_FILE="$GLOBAL_COMPOSE_DIR/.env"
  fi

  ssh "$SSH_TARGET" "mkdir -p ${REMOTE_DIR_QUOTED}/dist"
  scp Dockerfile docker-compose.yml .env .python-version "$SSH_TARGET:$REMOTE_DIR/"
  scp "$WHEEL_PATH" "$SSH_TARGET:$REMOTE_DIR/dist/"
  ssh "$SSH_TARGET" "chmod 600 ${REMOTE_DIR_QUOTED}/.env"

  echo "已上传配置和 wheel 到：$SSH_TARGET:$REMOTE_DIR"

  update_remote_env_version
  echo "已更新远程全局 .env：$REMOTE_GLOBAL_ENV_FILE"

  if [ "$RESTART_REMOTE" -eq 1 ]; then
    ssh "$SSH_TARGET" "cd $GLOBAL_COMPOSE_DIR_QUOTED && docker compose up -d --build --force-recreate --no-deps oss-server"
    echo "远程 oss-server 已强制重建；mysql/redis 未重启。"
  fi
fi

echo ""
echo "发版构建完成。"
echo "版本：$VERSION"
echo "Wheel：$WHEEL_PATH"

if [ "$UPLOAD" -eq 0 ]; then
  echo ""
  echo "如需上传并重启远程服务，可运行："
  echo "./scripts/release.sh $VERSION --ssh-target user@server --upload --restart-remote"
fi
