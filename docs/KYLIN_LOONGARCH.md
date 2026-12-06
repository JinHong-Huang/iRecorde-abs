# 龙芯 3A5000 + 银河麒麟 V10 桌面版部署与打包指南

本仓库已完成对 **龙芯 3A5000 + 银河麒麟 V10 桌面版**（兼容旧世界 `loongarch64` 与新世界 `loong64`、兼容 Python 3.8+）的原生适配：

- **零 Rust 编译依赖**：后端同时兼容 Pydantic v1（纯 Python）与 Pydantic v2，龙芯专用依赖清单（`web_app/backend/requirements-loongarch.txt` 与 `tcipa/tcipa_web/requirements-loongarch.txt`）使用纯 Python `pydantic<2` + `uvicorn` + `websockets`，避免在龙芯旧世界下卡死在 `pydantic-core` / `uvloop` 编译。
- **无需在龙芯安装 Node.js**：前端构建产物位于 `web_app/backend/static/` 与 `tcipa/tcipa_web/backend/static/`，在开发机执行完 `npm run build` 后将项目拷贝到龙芯即可直接运行或打包。
- **兼容麒麟安全中心（KYSEC）**：推荐直接用脚本创建桌面快捷方式以 Python 虚拟环境运行，不会触发麒麟安全中心对自编译未知可执行文件的拦截；同时也支持本机打包原生 `.deb`。

---

## 一、直接安装 GitHub Releases 预编译包（推荐）

GitHub Actions 已直接为龙芯旧世界（ABI 1.0、`/lib64/ld.so.1`、glibc 2.28，适用于银河麒麟 V10 / UOS 20 / Loongnix 20）产出原生二进制安装包：

- `eConEXG-Web-linux-loongarch64.deb` / `.rpm` / `.tar.gz`
- `TCIPA-Web-linux-loongarch64.deb` / `.rpm` / `.tar.gz`

在银河麒麟 V10 / UOS 20 / Loongnix 20 上下载对应 `.deb` 后直接安装：

```bash
sudo dpkg -i eConEXG-Web-linux-loongarch64.deb
sudo dpkg -i TCIPA-Web-linux-loongarch64.deb
```

> 若系统为龙芯**新世界**（Debian 13 / Loongnix 25，`dpkg --print-architecture` 输出 `loong64`），请改用 `*-linux-loong64.deb`。
> 若目标机器开启了麒麟安全中心（KYSEC）的「应用程序执行控制」，安装 `.deb` 后如提示未知程序拦截，请在「安全中心 → 应用程序控制」中放行 `/opt/econexg-web/eConEXG-Web` 与 `/opt/tcipa-web/TCIPA-Web`，或改用下方「源码虚拟环境方式」。

---

## 二、准备工作（如需在实机用源码脚本部署）

确认两个前端已编译生成静态产物（只需在有 Node.js 的机器上执行一次）：

```bash
make build-frontend
make tcipa-build
```

确认以下两个文件存在后，将整个仓库打包/拷贝至龙芯 3A5000 银河麒麟 V10 机器：
- `web_app/backend/static/index.html`
- `tcipa/tcipa_web/backend/static/index.html`

---

## 三、在龙芯 3A5000 银河麒麟 V10 上一键安装与启动（源码方式）

进入项目根目录执行：

```bash
chmod +x scripts/kylin_loongarch_setup.sh
./scripts/kylin_loongarch_setup.sh install
```

脚本会自动完成：
1. 识别旧世界（`loongarch64`）或新世界（`loong64`）与 Python 版本；
2. 通过 `apt` 安装 `gcc`、`python3-venv`、`python3-dev`、`python3-numpy`、`libusb-1.0` 等基础包；
3. 用本机 `gcc` 编译原生 `src/eConEXG/iSensysS/transform.so`（支持 iSensysS）；
4. 创建复用系统 `numpy` 的虚拟环境 `web_app/.venv`，安装纯 Python 版 FastAPI/Uvicorn/Pydantic 与 `pyEDFlib`（BDF 录制）；
5. 安装串口/USB udev 规则并将当前用户加入 `dialout` 组；
6. 在麒麟桌面（`~/桌面`）生成 **eConEXG 脑电采集控制台** 与 **TCIPA 注意力实验平台** 两个快捷方式。

> 若刚加入 `dialout` 组，建议**注销并重新登录桌面**一次，串口/USB 权限即可生效。

### 启动方式

- **方式 A（推荐）**：直接双击桌面上的 `eConEXG-Web` 或 `TCIPA-Web` 图标。
- **方式 B（命令行）**：
  ```bash
  # 仅启动 eConEXG-Web (127.0.0.1:18080)
  ./scripts/kylin_loongarch_setup.sh run-econexg

  # 仅启动 TCIPA-Web (127.0.0.1:18090)
  ./scripts/kylin_loongarch_setup.sh run-tcipa

  # 同时启动两套平台，并允许局域网手机/平板访问
  HOST=0.0.0.0 ./scripts/kylin_loongarch_setup.sh run-all
  ```

---

## 四、在麒麟 V10 本机打包龙芯原生 `.deb`（可选）

如果希望分发给同架构的其他麒麟 V10 龙芯电脑安装：

```bash
./scripts/kylin_loongarch_setup.sh build-deb
```

生成的安装包位于 `release_assets/`（旧世界自动命名为 `*-linux-loongarch64.deb`，新世界自动命名为 `*-linux-loong64.deb`），在同 ABI 世界的麒麟 V10 机器上安装：

```bash
sudo dpkg -i release_assets/eConEXG-Web-linux-loongarch64.deb
sudo dpkg -i release_assets/TCIPA-Web-linux-loongarch64.deb
```

> 若目标机器开启了麒麟安全中心（KYSEC）的「应用程序执行控制」，安装 `.deb` 后如提示未知程序拦截，请在「安全中心 → 应用程序控制」中放行 `/opt/econexg-web/eConEXG-Web` 与 `/opt/tcipa-web/TCIPA-Web`。

---

## 五、常见问题

1. **为什么龙芯同时有 `loongarch64` 和 `loong64` 两种包？**
   旧世界（`loongarch64`，`/lib64/ld.so.1`，glibc 2.28，对应银河麒麟 V10 / UOS 20 / Loongnix 20）与新世界（`loong64`，`/lib64/ld-linux-loongarch-lp64d.so.1`，对应 Debian 13 / Loongnix 25）二进制不互通；请通过 `dpkg --print-architecture` 确认本机架构后下载对应包。
2. **离线/内网环境如何更换镜像源？**
   ```bash
   PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ ./scripts/kylin_loongarch_setup.sh install
   ```
3. **LSL 推流与 iSensysC**：
   `pylsl` 底层 `liblsl` 在龙芯旧世界无官方预编译包，默认自动跳过；不影响 iRecorder、iFocus、DFocus、eConAlpha、iSensysS、BDF 录制及 TCIPA 全功能。
