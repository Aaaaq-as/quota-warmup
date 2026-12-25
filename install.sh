#!/usr/bin/env bash
set -euo pipefail

# install.sh — 将 quota-warmup Skill 以软链接方式同步安装到本机各 AI 工具全局 skills 目录

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_SRC="${REPO_ROOT}/skills/quota-warmup"
SKILL_NAME="quota-warmup"

TARGET="all"
ACTION="install"

usage() {
  cat <<'EOF'
用法: ./install.sh [--target all|antigravity|claude|codex|agents] [--uninstall]

选项:
  --target <name>   安装目标（默认 all：自动安装到所有已存在的全局 skills 目录）
                    可选: all, antigravity, claude, codex, agents
  --uninstall       移除已安装的软链接（不会删除本仓库源码）
  -h, --help        显示帮助
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      TARGET="${2:-}"
      shift 2
      ;;
    --uninstall)
      ACTION="uninstall"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[ERROR] 未知参数: $1" >&2
      usage
      exit 2
      ;;
  esac
done

if [[ ! -f "${SKILL_SRC}/SKILL.md" ]]; then
  echo "[ERROR] 未找到 Skill 源文件: ${SKILL_SRC}/SKILL.md" >&2
  exit 1
fi

chmod +x "${SKILL_SRC}/scripts/quota_warmup.py" "${SKILL_SRC}/scripts/quota_warmup_server.py"

install_one() {
  local label="$1"
  local base_dir="$2"
  local create_if_missing="$3"
  local dest="${base_dir}/${SKILL_NAME}"

  if [[ "${ACTION}" == "uninstall" ]]; then
    if [[ -L "${dest}" ]]; then
      rm "${dest}"
      echo "[OK] 已移除 ${label} 软链接: ${dest}"
    elif [[ -e "${dest}" ]]; then
      echo "[SKIP] ${dest} 不是软链接，为防误删已跳过"
    else
      echo "[INFO] ${label} 未安装 (${dest})"
    fi
    return
  fi

  if [[ ! -d "${base_dir}" ]]; then
    if [[ "${create_if_missing}" == "true" ]]; then
      mkdir -p "${base_dir}"
    else
      echo "[SKIP] ${label} 目录不存在，跳过: ${base_dir}"
      return
    fi
  fi

  if [[ -L "${dest}" ]]; then
    local current_target
    current_target="$(readlink "${dest}")"
    if [[ "${current_target}" == "${SKILL_SRC}" ]]; then
      echo "[OK] ${label} 已链接到最新路径: ${dest}"
      return
    fi
    rm "${dest}"
  elif [[ -e "${dest}" ]]; then
    echo "[WARN] ${dest} 已存在且不是软链接，跳过以免覆盖用户本地修改" >&2
    return
  fi

  ln -s "${SKILL_SRC}" "${dest}"
  echo "[OK] 已安装到 ${label}: ${dest} -> ${SKILL_SRC}"
}

case "${TARGET}" in
  all)
    install_one "Antigravity" "${HOME}/.gemini/config/skills" "true"
    install_one "Claude Code" "${HOME}/.claude/skills" "false"
    install_one "Codex"       "${HOME}/.codex/skills" "false"
    install_one "Agents"      "${HOME}/.agents/skills" "false"
    ;;
  antigravity)
    install_one "Antigravity" "${HOME}/.gemini/config/skills" "true"
    ;;
  claude)
    install_one "Claude Code" "${HOME}/.claude/skills" "true"
    ;;
  codex)
    install_one "Codex"       "${HOME}/.codex/skills" "true"
    ;;
  agents)
    install_one "Agents"      "${HOME}/.agents/skills" "true"
    ;;
  *)
    echo "[ERROR] 不支持的 --target: ${TARGET}" >&2
    usage
    exit 2
    ;;
esac
