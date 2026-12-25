# Quota Warmup — AI 5 小时额度错峰预热 Skill

> 起床前自动发一句极小 token 的 `"OK"`，提前按下 5 小时配额倒计时；等你 11:00 起床高强度干完第一轮，12:00 准时解锁新一轮满额——把白天 4 小时干等空窗，变成**双槽满血无缝连发**。

兼容 **Antigravity (Gemini CLI / Desktop)**、**Claude Code**、**Codex CLI** 与任意自定义 CLI，遵循开放 Agent Skills 规范，纯 Python 3 标准库实现（**零第三方依赖**）。

---

## 工作原理

```text
【传统用法：直接 11:00 开干】
11:00 第一条请求 ──► 5 小时窗口 (11:00 ~ 16:00)
12:00 第一轮烧光 ──► 卡死干等 4 小时直到 16:00！

【Quota Warmup：提前错峰起表】
07:00 macOS pmset 静默唤醒连网（可选）
07:02 发送 1 条极小 token "OK" ──► 5 小时窗口 (07:02 ~ 12:02)
11:00 起床全力干活（吃满第一轮）
12:02 准时刷新新一轮 5 小时满额 (12:02 ~ 17:02) ──► 0 等待连续输出！
```

### 自动反推公式（防算错）

只需告诉 AI「我几点开工、第一轮想先用多久（或几点刷新）」，Skill 会自动算好一切：

```text
预热激活时间   = 开工时间 + 首轮缓冲时长 - 窗口时长 + 安全偏移(默认 +2 分钟)
macOS 唤醒时间 = 预热激活时间 - 提前联网时长(默认 2 分钟)
```

- **防整点取整 / 时钟偏移**：默认 `+2 分钟`（如 `07:02`），避免 `06:59` 被部分平台按整点折算为 `06:00` 而提前 1 小时过期。
- **防空转告警**：如果你 11:00 起床却手动设了 `06:00` 激活（11:00 刚好到期白浪费），工具会自动拦截提示。
- **跨午夜星期移位**：若凌晨 03:00 开工需要前一天 23:02 预热，工作日 `Mon-Fri` 会自动前移为 `Sun-Thu`。

---

## 多平台支持与极简消耗策略

| 平台标识 | 对应工具 / 额度池 | 极简 Token 优化 | 智能防重机制 |
| :--- | :--- | :--- | :--- |
| `agy-gemini` | Antigravity Gemini 5 小时池 (`gemini-5h`) | `--effort low` + `--disable-slash-commands` + 轻量模型 | 触发前先用零消耗 `agy usage --json` 检测，窗口已活跃则自动跳过；触发后回读服务端精确刷新时间 |
| `agy-3p` | Antigravity Claude/GPT 5 小时池 (`3p-5h`) | 同上（独立额度池，按需开启） | 同上，独立检测 `3p-5h` 池 |
| `claude` | Claude Code CLI | `--tools ""` + `--strict-mcp-config` + 极短 `--system-prompt` + `--no-session-persistence` + `--model haiku` | 本地防抖保护 + 空沙箱目录运行，不污染会话历史 |
| `codex` | OpenAI Codex CLI | `codex exec --ephemeral --no-read-memories --no-subagents --ignore-rules --effort low --reasoning-summary none -s read-only` | 空沙箱目录隔离运行 + JSONL token 解析 |
| `custom` | 任意自定义 CLI | 用户自定义 `command` 数组 | 支持统一日志与防抖 |

---

## 快速安装为 Agent Skill

```bash
git clone https://github.com/Aaaaq-as/quota-warmup.git
cd quota-warmup
./install.sh --target all
```

`install.sh` 会自动以软链接方式同步安装到已存在的全局目录（也可按需指定 `--target antigravity` / `claude` / `codex` / `agents`）：
- `~/.gemini/config/skills/quota-warmup` (Antigravity)
- `~/.claude/skills/quota-warmup` (Claude Code)
- `~/.codex/skills/quota-warmup` (Codex)
- `~/.agents/skills/quota-warmup` (通用 Agents 目录)

装好后，直接对任意 AI 助手说：
> **「帮我打开 quota-warmup 的设置页面」**（AI 会自动启动本地控制面板并在浏览器打开，所见即所得配置一切）
> 或直接对话配置：
> **「帮我用 quota-warmup 配置一下额度预热：每天 11 点开始干活，希望 12 点准时刷新新一轮额度。」**

---

## 本地可视化控制面板（零构建，开箱即用）

无需 `npm install` 或任何前端构建，纯 Python 3 启动本地交互页（仅绑定 `127.0.0.1`，带 Host/Origin/CSRF 令牌保护）：

```bash
python3 skills/quota-warmup/scripts/quota_warmup.py ui
```

启动后自动打开 `http://127.0.0.1:18765/`，在页面中可直接完成：
- 输入开工时间与缓冲时长，实时查看 **24 小时错峰时间轴**与空转告警
- 勾选要预热的 AI 平台（`agy-gemini` / `agy-3p` / `claude` / `codex`）并选择轻量模型
- 查看 **Antigravity 实时 5 小时 / 周额度池余量与倒计时**
- 一键执行**零消耗干跑验证**或**立即实测预热**，实时查看历史日志
- 一键安装 / 卸载 macOS `launchd` 定时任务，或复制 Linux `cron` / Antigravity Automation / `pmset` 唤醒命令

---

## 命令行直接使用（不依赖页面）

```bash
SCRIPT="skills/quota-warmup/scripts/quota_warmup.py"

# 1. 环境体检（探测已安装的 CLI、时区、电源与定时状态）
python3 "$SCRIPT" doctor

# 2. 试算时间方案（不落盘、不耗 token）
python3 "$SCRIPT" plan --work-start 11:00 --buffer-minutes 60 --days daily

# 3. 写入配置（可按需勾选平台）
python3 "$SCRIPT" configure \
  --work-start 11:00 \
  --buffer-minutes 60 \
  --days daily \
  --providers agy-gemini,claude,codex

# 4. 零消耗干跑验证（必做）
python3 "$SCRIPT" run --dry-run

# 5. 预览并安装 macOS launchd 定时任务（Linux 可用 --backend cron）
python3 "$SCRIPT" schedule --backend launchd
python3 "$SCRIPT" schedule --backend launchd --install

# 6. 如 Mac 夜间会睡眠，获取精确的 pmset 定时唤醒命令
python3 "$SCRIPT" wake

# 7. 起床一眼查看今早是否成功起表 + 实时 5h 倒计时
python3 "$SCRIPT" status
```

---

## macOS 睡眠与合盖唤醒要点

- `launchd` 不会自行唤醒睡眠中的 Mac；需配合 `pmset repeat wake` 提前 2 分钟唤醒（脚本运行前会自动等待 Wi-Fi 恢复最多 45 秒）。
- MacBook 合盖夜间睡眠时，**接通电源**可在 DarkWake 状态下顺利联网完成预热；纯电池合盖可能跳过唤醒。
- 详细说明见 [skills/quota-warmup/references/macos-sleep-and-pmset.md](./skills/quota-warmup/references/macos-sleep-and-pmset.md)。

---

## 运行单元测试

```bash
python3 -m unittest discover -s tests -v
```

---

## 安全与合规边界

- 本项目仅通过你本机已登录的官方 CLI / 原生 Automation 每日发起 1 次极简合法消息，不绕过任何权限、不伪造请求、不访问私有未公开端点。
- 所有命令在空沙箱目录 `~/.quota-warmup/sandbox` 中执行，不读取你的代码仓库。
- 错峰预热只优化单日 5 小时窗口的衔接体验，不会增加各平台设定的周总额度上限。

## License

MIT — 见 [LICENSE](./LICENSE)。
