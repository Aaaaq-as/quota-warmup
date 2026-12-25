---
name: quota-warmup
description: >-
  Launch a bilingual local interactive Web UI (English default, top-left EN/ZH
  toggle) or CLI workflow to schedule minimal-token pre-warming pings that start
  5-hour AI quota windows early (Antigravity, Claude Code, Codex, or custom
  CLIs), with live/local quota visibility (Antigravity live API, Codex local
  rate_limits snapshot, Claude Code local activity estimate). Use when the user
  asks to open the quota warmup page/UI, pre-warm or activate AI 5-hour quota,
  set a wake-up/quota activation time, align rolling 5-hour limits with their
  work schedule, configure macOS pmset sleep wake, or check/uninstall their
  quota warmup schedule.
  适用于打开额度预热可视化控制页面、设置 AI 5 小时额度提前激活/错峰预热、查看 Antigravity/Codex/Claude 额度与预热日志、或配置 macOS 睡眠定时唤醒。
---

# Quota Warmup (AI 额度错峰预热)

通过极小 token 请求提前启动 5 小时配额倒计时，让用户在起床高强度干完第一轮后立刻无缝衔接新一轮满额额度，消除白天数小时的等待空窗期。

- 核心脚本：[scripts/quota_warmup.py](./scripts/quota_warmup.py)（纯 Python 3 标准库，零外部依赖）
- 本地可视化控制面板：[scripts/quota_warmup_server.py](./scripts/quota_warmup_server.py) + [web/](./web/)（仅监听 `127.0.0.1`，零构建依赖）
- 平台机制与防坑说明：[references/platform-mechanics.md](./references/platform-mechanics.md)
- macOS 睡眠与 `pmset` 唤醒指南：[references/macos-sleep-and-pmset.md](./references/macos-sleep-and-pmset.md)
- 配置模板：[examples/config.example.json](./examples/config.example.json) / [examples/antigravity-sidecar.example.json](./examples/antigravity-sidecar.example.json)

## 核心公式与防呆校验

不要让用户心算激活时刻——先问「几点开工 + 首轮想先用多久（或几点刷新）」，由脚本反推：

```text
预热激活时间 = 开工时间 + 首轮缓冲时长 - 窗口时长 + 安全偏移(默认 +2 分钟)
macOS 唤醒时间 = 预热激活时间 - 提前联网时长(默认 2 分钟)
```

> 例如：11:00 开工、希望 12:00 准时刷新（5 小时窗口）→ `07:02` 激活、`07:00` 唤醒 Mac。
> **常见误区**：若 11:00 起床却在 06:00 激活，5 小时窗口会在 11:00 刚好到期，第一轮额度直接白过期。脚本的 `plan` 命令会自动拦截并告警此类配置。

## 入口一：打开本地可视化页面（推荐，所见即所得）

当用户希望**在网页里直接拖拽/点选交互**（或直接说“帮我打开额度预热页面 / 打开 quota-warmup 界面”）时，直接为其在后台启动本地 Web UI 服务并打开浏览器：

```bash
python3 <SCRIPT> ui --port 18765
```

- 默认绑定 `http://127.0.0.1:18765/`（若端口被占用会自动顺延空闲端口并在终端打印实际 URL）。
- 如果由 Agent 自己通过浏览器工具（如 Edge DevTools / 内置浏览器）打开页面，加 `--no-open` 启动后台守护进程后，再导航到输出的 `http://127.0.0.1:<port>/`。
- 页面内已直接打通：**实时 24 小时错峰时间轴计算、多平台开关与模型补全、实时 Antigravity 5h 额度池倒计时、零消耗干跑验证、一键安装/卸载 `launchd`、以及一键复制 `pmset` 唤醒命令**。

## 入口二：纯命令行 / 对话式配置流程

所有命令中的 `<SCRIPT>` 指本 Skill 目录下的 `scripts/quota_warmup.py`。

### 1. 环境体检

先探测本机已安装的 CLI（`agy`、`claude`、`codex`）、时区、现有 `launchd` 与电源状态：

```bash
python3 <SCRIPT> doctor
```

### 2. 确认作息与目标平台，计算预热计划

向用户确认以下信息（若用户已在首句给出则直接沿用）：
- **开工时间**（`--work-start HH:MM`，如 `11:00`）与**首轮缓冲**（`--buffer-minutes 60` 或 `--refresh-at 12:00`）
- **生效日期**（`--days daily` / `weekdays` / `weekends` / `mon,wed,fri`）
- **目标平台**（按 `doctor` 探测结果勾选：`agy-gemini`、`agy-3p`、`claude`、`codex`）

先用 `plan` 计算并向用户核对时间线（不落盘、不消耗 token）：

```bash
python3 <SCRIPT> plan --work-start 11:00 --buffer-minutes 60 --days daily
```

### 3. 写入配置文件

```bash
python3 <SCRIPT> configure \
  --work-start 11:00 \
  --buffer-minutes 60 \
  --days daily \
  --providers agy-gemini,claude,codex
```

- Antigravity 内部有两个独立 5 小时池：`agy-gemini`（Gemini 模型池）与 `agy-3p`（Claude/GPT 模型池），按需勾选即可。
- 如需先看完整配置再写盘，先加 `--print-only`。

### 4. 零消耗干跑验证（必做）

在注册定时任务前，**必须**先执行一次 `--dry-run`，确认所有 CLI 路径、精简参数及 `agy usage` 实时预检均正常：

```bash
python3 <SCRIPT> run --dry-run
```

> 若用户明确要求现在立刻真跑一次单平台测试，再去掉 `--dry-run`（例如 `python3 <SCRIPT> run --provider agy-gemini`）。注意 `agy-*` 默认开启 `skip_if_active`，如果当前 5 小时窗口已在运行会自动跳过，零浪费。

### 5. 预览并注册定时任务

**先预览再安装**，向用户展示生成的定时任务内容并确认后再加 `--install`：

- **macOS 统一调度（推荐，支持多平台且不依赖 GUI 打开）**：
  ```bash
  python3 <SCRIPT> schedule --backend launchd          # 预览 plist
  python3 <SCRIPT> schedule --backend launchd --install # 写入并 bootstrap
  ```
- **仅 Antigravity 原生 Automation 面板**：
  ```bash
  python3 <SCRIPT> schedule --backend antigravity-sidecar --install
  ```
  写入 `~/.gemini/config/sidecars/quota-warmup/sidecar.json` 后，提示用户在 Antigravity Automations 面板手动启用 **Daily AI Quota Warmup**（**严禁**脚本或 Agent 自动修改 `user_config.json` 强行开启）。
- **Linux / 通用 cron**：
  ```bash
  python3 <SCRIPT> schedule --backend cron
  ```

### 6. 配置 macOS 睡眠唤醒（如 Mac 夜间会合盖/睡眠）

读取本机现有 `pmset -g sched` 并生成精确唤醒命令：

```bash
python3 <SCRIPT> wake
```

- **禁止**在无授权时静默执行 `sudo pmset`。将生成的 `sudo pmset repeat wake ...` 与取消命令展示给用户在终端亲自执行，并提醒用户注意插电/合盖条件（详见 [references/macos-sleep-and-pmset.md](./references/macos-sleep-and-pmset.md)）。

### 7. 日常查看状态与卸载

- **起床检查是否已成功起表 + 实时 5h 倒计时**：
  ```bash
  python3 <SCRIPT> status
  ```
- **完整卸载**：
  ```bash
  python3 <SCRIPT> uninstall          # 卸载 launchd（保留配置与日志）
  python3 <SCRIPT> uninstall --purge  # 一并清除 ~/.quota-warmup
  ```

## 安全与合规边界

- 仅通过各平台官方已登录 CLI / 原生 Automation 发起每日 1 次极简合法对话，不伪造凭据、不绕过限流、不抓取未公开接口。
- 所有预热进程都在空目录 `~/.quota-warmup/sandbox` 中执行，不读取任何业务代码库、不持久化多余会话记录。
- 预热只优化单日 5 小时窗口错峰衔接，不增加任何平台的周总额度上限。
