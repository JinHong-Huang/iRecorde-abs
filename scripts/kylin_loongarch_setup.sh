#!/usr/bin/env bash
# ==============================================================================
# eConEXG-Web & TCIPA-Web — 龙芯 3A5000 / 银河麒麟 V10 桌面版一键安装、运行与打包脚本
#
# 特性：
#   - 自动识别龙芯旧世界 (/lib64/ld.so.1 -> loongarch64) 与新世界 (loong64)
#   - 兼容麒麟 V10 桌面版自带 Python 3.8 及以上版本（无需 Rust 工具链）
#   - 优先复用系统 apt 预编译 python3-numpy，避免在 3A5000 上长时间编译
#   - 自动用本机 gcc 重编译 iSensysS/transform.so
#   - 复用预构建前端静态产物 (backend/static/)，无需在龙芯上安装 Node.js
#   - 支持一键安装、启动、创建桌面快捷方式（避免 KYSEC 拦截自建 ELF）、打包 .deb
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENV_DIR="${REPO_ROOT}/web_app/.venv"
VENV_PY="${VENV_DIR}/bin/python"
VENV_PIP="${VENV_DIR}/bin/pip"

HOST="${HOST:-127.0.0.1}"
ECONEXG_PORT="${ECONEXG_PORT:-18080}"
TCIPA_PORT="${TCIPA_PORT:-18090}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"

HAS_ECONEXG=0
HAS_TCIPA=0
[ -f "${REPO_ROOT}/web_app/backend/main.py" ] && HAS_ECONEXG=1
[ -f "${REPO_ROOT}/tcipa/tcipa_web/backend/main.py" ] && HAS_TCIPA=1

info()  { printf '\033[1;34m[INFO]\033[0m %s\n' "$*"; }
ok()    { printf '\033[1;32m[ OK ]\033[0m %s\n' "$*"; }
warn()  { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
error() { printf '\033[1;31m[ERR ]\033[0m %s\n' "$*" >&2; }

detect_env() {
  ARCH="$(uname -m)"
  if [ -e /lib64/ld-linux-loongarch-lp64d.so.1 ]; then
    ABI_WORLD="New World (loong64)"
  elif [ -e /lib64/ld.so.1 ]; then
    ABI_WORLD="Old World (loongarch64)"
  else
    ABI_WORLD="Standard (${ARCH})"
  fi
  DPKG_ARCH="$(dpkg --print-architecture 2>/dev/null || echo "${ARCH}")"
  OS_PRETTY="$(grep -E '^PRETTY_NAME=' /etc/os-release 2>/dev/null | head -n1 | cut -d= -f2- | tr -d '"' || uname -s)"
  PY_VER="$("${PYTHON_BIN}" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")' 2>/dev/null || echo "missing")"

  info "系统环境 : ${OS_PRETTY}"
  info "CPU/ABI  : ${ARCH} | ${ABI_WORLD} | dpkg=${DPKG_ARCH}"
  info "Python   : ${PYTHON_BIN} (${PY_VER})"
}

check_frontend_static() {
  local missing=0
  if [ "${HAS_ECONEXG}" -eq 1 ] && [ ! -f "${REPO_ROOT}/web_app/backend/static/index.html" ]; then
    warn "缺少 eConEXG-Web 前端构建产物: web_app/backend/static/index.html"
    missing=1
  fi
  if [ "${HAS_TCIPA}" -eq 1 ] && [ ! -f "${REPO_ROOT}/tcipa/tcipa_web/backend/static/index.html" ]; then
    warn "缺少 TCIPA-Web 前端构建产物: tcipa/tcipa_web/backend/static/index.html"
    missing=1
  fi
  if [ "${missing}" -eq 1 ]; then
    if command -v npm >/dev/null 2>&1; then
      info "检测到 npm，正在构建前端静态文件..."
      if [ "${HAS_ECONEXG}" -eq 1 ] && [ -d "${REPO_ROOT}/web_app/frontend" ]; then
        (cd "${REPO_ROOT}/web_app/frontend" && npm install && npm run build)
      fi
      if [ "${HAS_TCIPA}" -eq 1 ] && [ -d "${REPO_ROOT}/tcipa/tcipa_web/frontend" ]; then
        (cd "${REPO_ROOT}/tcipa/tcipa_web/frontend" && npm install && npm run build)
      fi
    else
      warn "未检测到 npm。请先在开发机运行 'make build-frontend && make tcipa-build' 并将 backend/static/ 目录一并拷贝到龙芯机器。"
    fi
  else
    ok "已就绪预构建前端静态文件（无需在龙芯安装 Node.js）。"
  fi
}

install_system_deps() {
  if ! command -v apt-get >/dev/null 2>&1; then
    warn "未检测到 apt-get，跳过系统包安装；请自行确保已安装 gcc、python3-venv、python3-dev、python3-numpy、libusb-1.0。"
    return
  fi
  info "安装麒麟/Debian 系统依赖（需要 sudo 权限）..."
  sudo apt-get update
  # Core build, venv, USB, and prebuilt numpy (avoids slow source build on 3A5000)
  sudo apt-get install -y \
    gcc g++ make file dpkg-dev \
    python3-venv python3-pip python3-dev \
    python3-numpy python3-serial \
    libusb-1.0-0 libusb-1.0-0-dev || true
  # Optional helpers (cython3 accelerates pyEDFlib compilation; bluez supports Bluetooth iRecorder)
  sudo apt-get install -y cython3 python3-wheel python3-setuptools bluez || true
}

compile_transform_so() {
  local src="${REPO_ROOT}/src/eConEXG/iSensysS/transform.c"
  local dst="${REPO_ROOT}/src/eConEXG/iSensysS/transform.so"
  if [ -f "${src}" ] && command -v gcc >/dev/null 2>&1; then
    info "使用本机 gcc 编译原生 iSensysS/transform.so..."
    gcc -O2 -shared -fPIC "${src}" -o "${dst}"
    file "${dst}" || true
    ok "已编译本机原生 transform.so"
  else
    warn "未找到 gcc 或 transform.c，跳过 transform.so 编译（仅 iSensysS 需要）。"
  fi
}

setup_python_venv() {
  info "创建 Python 虚拟环境（复用系统 python3-numpy）: ${VENV_DIR}"
  if [ ! -x "${VENV_PY}" ]; then
    "${PYTHON_BIN}" -m venv --system-site-packages "${VENV_DIR}"
  fi

  local pip_args=(-i "${PIP_INDEX_URL}")
  info "使用 PyPI 源: ${PIP_INDEX_URL}"

  # Keep pip modern enough for PEP 517 without breaking Python 3.8
  "${VENV_PY}" -m pip install "${pip_args[@]}" --upgrade "pip<25" wheel setuptools || true

  local req_file="${REPO_ROOT}/web_app/backend/requirements-loongarch.txt"
  if [ ! -f "${req_file}" ]; then
    req_file="${REPO_ROOT}/tcipa/tcipa_web/requirements-loongarch.txt"
  fi
  info "安装纯 Python 龙芯兼容依赖（Pydantic v1 + 纯 Python uvicorn，零 Rust 编译）..."
  "${VENV_PIP}" install "${pip_args[@]}" -r "${req_file}"

  if [ "${HAS_ECONEXG}" -eq 1 ]; then
    info "以可编辑模式安装 eConEXG SDK..."
    "${VENV_PIP}" install "${pip_args[@]}" --no-deps --no-build-isolation -e "${REPO_ROOT}"

    info "安装 USB 支持 (pyusb)..."
    "${VENV_PIP}" install "${pip_args[@]}" "pyusb>=1.2.1" || warn "pyusb 安装失败（仅影响 iSensysS USB 设备）"

    info "尝试安装 BDF 录制支持 (pyEDFlib，优先复用系统 numpy/cython)..."
    if "${VENV_PY}" -c "import pyedflib" 2>/dev/null; then
      ok "pyEDFlib 已可用"
    else
      if ! "${VENV_PY}" -c "import Cython" 2>/dev/null; then
        "${VENV_PIP}" install "${pip_args[@]}" "Cython<3.1" || true
      fi
      if "${VENV_PIP}" install "${pip_args[@]}" --no-build-isolation "pyEDFlib>=0.1.38"; then
        ok "pyEDFlib 编译安装成功（BDF 录制已就绪）"
      elif "${VENV_PIP}" install "${pip_args[@]}" "pyEDFlib>=0.1.38"; then
        ok "pyEDFlib 安装成功（BDF 录制已就绪）"
      else
        warn "pyEDFlib 未能自动编译（不影响实时波形、阻抗与 TCIPA 实验；若需 BDF 录制请检查 gcc/python3-dev/cython3）。"
      fi
    fi
  fi

  info "验证核心模块导入..."
  if [ "${HAS_ECONEXG}" -eq 1 ]; then
    PYTHONPATH="${REPO_ROOT}:${REPO_ROOT}/src" "${VENV_PY}" - <<'PY'
import fastapi, numpy, pydantic, serial, uvicorn, websockets
import eConEXG
from web_app.backend.main import app as econ_app
print(f"eConEXG-Web OK: fastapi={fastapi.__version__}, pydantic={pydantic.__version__}, numpy={numpy.__version__}")
try:
    import pyedflib
    print(f"Optional BDF OK: pyedflib={pyedflib.__version__}")
except Exception as e:
    print(f"Optional BDF unavailable: {e}")
PY
  fi
  if [ "${HAS_TCIPA}" -eq 1 ]; then
    PYTHONPATH="${REPO_ROOT}/tcipa/tcipa_web" "${VENV_PY}" -c "from backend.main import app; print('TCIPA-Web import OK')"
  fi
  ok "所有核心运行环境校验通过！"
}

install_udev_rules() {
  info "配置 USB / 串口 udev 规则与 dialout 用户组..."
  if [ -x "${REPO_ROOT}/web_app/packaging/install_udev_rules.sh" ]; then
    sudo bash "${REPO_ROOT}/web_app/packaging/install_udev_rules.sh" || warn "eConEXG udev 规则安装跳过"
  fi
  if [ -x "${REPO_ROOT}/tcipa/tcipa_web/packaging/install_udev_rules.sh" ]; then
    sudo bash "${REPO_ROOT}/tcipa/tcipa_web/packaging/install_udev_rules.sh" || warn "TCIPA udev 规则安装跳过"
  fi
  if id -nG "${USER}" 2>/dev/null | grep -qw dialout; then
    ok "当前用户 ${USER} 已在 dialout 组"
  else
    sudo usermod -aG dialout "${USER}" 2>/dev/null || true
    warn "已将 ${USER} 加入 dialout 组，建议注销重新登录后生效以访问串口设备。"
  fi
}

create_desktop_shortcuts() {
  local desktop_dir=""
  if [ -d "${HOME}/桌面" ]; then
    desktop_dir="${HOME}/桌面"
  elif [ -d "${HOME}/Desktop" ]; then
    desktop_dir="${HOME}/Desktop"
  fi
  local app_dir="${HOME}/.local/share/applications"
  mkdir -p "${app_dir}"

  if [ "${HAS_ECONEXG}" -eq 1 ]; then
    local econ_desktop="${app_dir}/econexg-web-kylin.desktop"
    cat > "${econ_desktop}" <<EOF
[Desktop Entry]
Type=Application
Name=eConEXG Web Console
Name[zh_CN]=eConEXG 脑电采集控制台
Comment=eConEXG EEG/EMG Web Console (${HOST}:${ECONEXG_PORT})
Exec=bash -lc '"${SCRIPT_DIR}/kylin_loongarch_setup.sh" run-econexg'
Terminal=true
Categories=Science;Education;Utility;
EOF
    chmod +x "${econ_desktop}"
    if [ -n "${desktop_dir}" ]; then
      cp "${econ_desktop}" "${desktop_dir}/eConEXG-Web.desktop"
      chmod +x "${desktop_dir}/eConEXG-Web.desktop"
    fi
  fi

  if [ "${HAS_TCIPA}" -eq 1 ]; then
    local tcipa_desktop="${app_dir}/tcipa-web-kylin.desktop"
    cat > "${tcipa_desktop}" <<EOF
[Desktop Entry]
Type=Application
Name=TCIPA Web
Name[zh_CN]=TCIPA 注意力实验平台
Comment=TCIPA Cognitive Sustained Attention Platform (${HOST}:${TCIPA_PORT})
Exec=bash -lc '"${SCRIPT_DIR}/kylin_loongarch_setup.sh" run-tcipa'
Terminal=true
Categories=Science;Education;Utility;
EOF
    chmod +x "${tcipa_desktop}"
    if [ -n "${desktop_dir}" ]; then
      cp "${tcipa_desktop}" "${desktop_dir}/TCIPA-Web.desktop"
      chmod +x "${desktop_dir}/TCIPA-Web.desktop"
    fi
  fi

  if [ -n "${desktop_dir}" ]; then
    ok "已在桌面 (${desktop_dir}) 与开始菜单创建快捷方式（直接运行 Python 源码，不触发麒麟 KYSEC 未知程序拦截）。"
  else
    ok "已在应用菜单 (${app_dir}) 创建快捷方式。"
  fi
}

ensure_venv() {
  if [ ! -x "${VENV_PY}" ]; then
    error "尚未安装虚拟环境，请先运行: ./scripts/kylin_loongarch_setup.sh install"
    exit 1
  fi
}

cmd_install() {
  detect_env
  check_frontend_static
  install_system_deps
  compile_transform_so
  setup_python_venv
  install_udev_rules
  create_desktop_shortcuts
  echo ""
  ok "============================================================"
  ok "麒麟 V10 龙芯环境安装完成！"
  ok "启动 eConEXG-Web : ./scripts/kylin_loongarch_setup.sh run-econexg"
  ok "启动 TCIPA-Web   : ./scripts/kylin_loongarch_setup.sh run-tcipa"
  ok "同时启动两套平台 : ./scripts/kylin_loongarch_setup.sh run-all"
  ok "打包原生 .deb    : ./scripts/kylin_loongarch_setup.sh build-deb"
  ok "============================================================"
}

cmd_run_econexg() {
  ensure_venv
  info "启动 eConEXG-Web: http://${HOST}:${ECONEXG_PORT}"
  cd "${REPO_ROOT}"
  PYTHONPATH="${REPO_ROOT}:${REPO_ROOT}/src" exec "${VENV_PY}" -m web_app.backend.launcher \
    --host "${HOST}" --port "${ECONEXG_PORT}"
}

cmd_run_tcipa() {
  ensure_venv
  info "启动 TCIPA-Web: http://${HOST}:${TCIPA_PORT}"
  cd "${REPO_ROOT}/tcipa/tcipa_web"
  PYTHONPATH="${REPO_ROOT}/tcipa/tcipa_web" exec "${VENV_PY}" -m backend.launcher \
    --host "${HOST}" --port "${TCIPA_PORT}"
}

cmd_run_all() {
  ensure_venv
  info "同时启动 eConEXG-Web (http://${HOST}:${ECONEXG_PORT}) 与 TCIPA-Web (http://${HOST}:${TCIPA_PORT})"
  cd "${REPO_ROOT}"
  PYTHONPATH="${REPO_ROOT}:${REPO_ROOT}/src" "${VENV_PY}" -m web_app.backend.launcher \
    --host "${HOST}" --port "${ECONEXG_PORT}" &
  local pid1=$!
  trap 'kill "${pid1}" 2>/dev/null || true; wait "${pid1}" 2>/dev/null || true' EXIT INT TERM
  sleep 1
  (
    cd "${REPO_ROOT}/tcipa/tcipa_web"
    PYTHONPATH="${REPO_ROOT}/tcipa/tcipa_web" "${VENV_PY}" -m backend.launcher \
      --host "${HOST}" --port "${TCIPA_PORT}"
  )
}

cmd_build_deb() {
  ensure_venv
  detect_env
  check_frontend_static
  compile_transform_so

  if ! "${VENV_PY}" -c "import PyInstaller" 2>/dev/null; then
    info "在虚拟环境中编译安装 PyInstaller（龙芯需源码编译 bootloader）..."
    "${VENV_PIP}" install -i "${PIP_INDEX_URL}" packaging altgraph pyinstaller-hooks-contrib setuptools wheel
    PYINSTALLER_COMPILE_BOOTLOADER=1 "${VENV_PIP}" install -i "${PIP_INDEX_URL}" --no-build-isolation --no-binary pyinstaller pyinstaller
  fi

  local ver="${VERSION:-1.0.0}"
  local out_dir="${REPO_ROOT}/release_assets"
  mkdir -p "${out_dir}"

  if [ "${HAS_ECONEXG}" -eq 1 ]; then
    local allow_no_bdf="0"
    if ! "${VENV_PY}" -c "import pyedflib" 2>/dev/null; then
      warn "未检测到 pyEDFlib，启用 ECONEXG_ALLOW_NO_BDF=1 继续打包（不含 BDF 导出）。"
      allow_no_bdf="1"
    fi
    info "使用 PyInstaller 打包 eConEXG-Web（复用预构建前端）..."
    (
      cd "${REPO_ROOT}"
      ECONEXG_ALLOW_NO_BDF="${allow_no_bdf}" PYTHONPATH="${REPO_ROOT}:${REPO_ROOT}/src" \
        "${VENV_PY}" web_app/packaging/build_local.py --skip-frontend
      cp web_app/packaging/install_udev_rules.sh dist_out/eConEXG-Web/
      cp web_app/packaging/README_RELEASE.md dist_out/eConEXG-Web/
      chmod +x dist_out/eConEXG-Web/eConEXG-Web dist_out/eConEXG-Web/install_udev_rules.sh
      "${VENV_PY}" scripts/build_linux_packages.py \
        --app econexg --arch auto --formats deb \
        --dist-dir dist_out/eConEXG-Web --out-dir "${out_dir}" --version "${ver}"
    )
  fi

  if [ "${HAS_TCIPA}" -eq 1 ]; then
    info "使用 PyInstaller 打包 TCIPA-Web（复用预构建前端）..."
    (
      cd "${REPO_ROOT}"
      PYTHONPATH="${REPO_ROOT}/tcipa/tcipa_web" \
        "${VENV_PY}" tcipa/tcipa_web/packaging/build_local.py --skip-frontend
      cp tcipa/tcipa_web/packaging/install_udev_rules.sh dist_out/TCIPA-Web/
      cp tcipa/tcipa_web/packaging/README_RELEASE.md dist_out/TCIPA-Web/
      chmod +x dist_out/TCIPA-Web/TCIPA-Web dist_out/TCIPA-Web/install_udev_rules.sh
      "${VENV_PY}" scripts/build_linux_packages.py \
        --app tcipa --arch auto --formats deb \
        --dist-dir dist_out/TCIPA-Web --out-dir "${out_dir}" --version "${ver}"
    )
  fi

  ok "龙芯原生 .deb 打包完成，输出目录: ${out_dir}"
  ls -lh "${out_dir}"/*.deb
}

usage() {
  cat <<EOF
用法: ./scripts/kylin_loongarch_setup.sh <命令>

命令:
  install       一键安装系统依赖、编译 transform.so、创建虚拟环境、配置 udev 与桌面快捷方式
  run-econexg   启动 eConEXG-Web (默认 http://${HOST}:${ECONEXG_PORT})
  run-tcipa     启动 TCIPA-Web   (默认 http://${HOST}:${TCIPA_PORT})
  run-all       同时启动 eConEXG-Web 和 TCIPA-Web
  desktop       仅创建/刷新桌面与开始菜单快捷方式
  build-deb     在本机使用 PyInstaller 打包龙芯原生 .deb 安装包 (输出至 release_assets/)

可选环境变量:
  HOST=0.0.0.0                  允许局域网手机/平板访问 (默认 127.0.0.1)
  ECONEXG_PORT=18080            eConEXG-Web 端口
  TCIPA_PORT=18090              TCIPA-Web 端口
  PIP_INDEX_URL=...             自定义 PyPI 镜像源 (默认清华源)
  PYTHON_BIN=python3            指定 Python 解释器路径
EOF
}

case "${1:-}" in
  install)      cmd_install ;;
  run-econexg)  cmd_run_econexg ;;
  run-tcipa)    cmd_run_tcipa ;;
  run-all)      cmd_run_all ;;
  desktop)      create_desktop_shortcuts ;;
  build-deb)    cmd_build_deb ;;
  *)            usage; exit 1 ;;
esac
