#!/usr/bin/env bash
# 用于源码树的本地开发和测试。生产环境加载版本包中的安装前缀。
LITE3_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
export LITE3_ROOT
export LITE3_CONFIG_DIR="${LITE3_CONFIG_DIR:-$LITE3_ROOT/out/dev/config}"
export LITE3_RUN_DIR="${LITE3_RUN_DIR:-$LITE3_ROOT/out/dev/run}"
export LITE3_DATA_DIR="${LITE3_DATA_DIR:-$LITE3_ROOT/out/dev/data}"
for project in "$LITE3_ROOT"/packages/* "$LITE3_ROOT"/services/*; do
    if [[ -f "$project/pyproject.toml" ]]; then
        export PYTHONPATH="$project${PYTHONPATH:+:$PYTHONPATH}"
    fi
done
if [[ -x "$LITE3_ROOT/out/dev/venv/bin/python3" ]] && [[ -z "${LITE3_SYSTEM_PYTHON:-}" ]]; then
    export PATH="$LITE3_ROOT/out/dev/venv/bin:$PATH"
fi
export PYTHONDONTWRITEBYTECODE=1
