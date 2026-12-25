# 各 AI 平台 5 小时窗口机制与极简 Token 策略

本参考文档说明 `quota-warmup` 对不同 AI 平台的适配细节、实测可用的最小化参数与真实边界条件。

## 1. 为什么「错峰起表」有效？

多数订阅制 AI 编程工具采用**「从本周期第一条请求开始计时 5 小时」**（Rolling / Session 5h Window）的限额模型：

```text
【不预热】
11:00 起床发第一条 -> 窗口 11:00 ~ 16:00
12:00 高强度用完第一轮额度 -> 干等 4 小时直到 16:00 才能继续！

【07:02 极简预热】
07:02 发 1 句 "OK" -> 窗口 07:02 ~ 12:02（消耗仅几十~几百 token）
11:00 起床高强度用完第一轮 -> 12:02 准时刷新第二轮满额（12:02 ~ 17:02）
-> 白天连续两轮满血火力，中间 0 等待！
```

### 必须了解的 3 个真实边界

1. **熬夜旧窗口吞并**：如果你凌晨 3:00 还在用 AI，旧的 5 小时窗口是 `03:00 ~ 08:00`。此时 `07:02` 发出的预热请求会落入旧窗口内，**不会**开启 `07:02 ~ 12:02` 的新窗口。
   - 对 Antigravity (`agy-*`)，`quota_warmup.py` 会在执行前自动调用零消耗的 `agy usage --json` 检查当前 5 小时窗口是否活跃；若仍在旧窗口内，自动跳过并记录精确重置时间，不浪费 token。
2. **整点向下取整 & 时钟偏移**：部分平台会将窗口起始时间向下取整到整点（例如 `06:59` 会被算成 `06:00`，导致 `11:00` 就过期）。因此脚本默认加 `+2 分钟` 安全偏移（如 `07:02`），稳稳落在目标小时之后。
3. **周限额不受此技巧扩容**：预热只消除单日 5 小时窗口之间的等待空窗，不会增加平台设定的周总额度上限；不过每天 1 次极简 `OK` 回复对周额度的消耗几乎可以忽略不计。

---

## 2. 各平台极简 Token 调用策略

所有 CLI 均在空目录 `~/.quota-warmup/sandbox` 中以非交互方式执行（`stdin=DEVNULL`），避免加载工作区的 `CLAUDE.md`、`AGENTS.md`、Git 仓库索引或历史会话。

### Antigravity (`agy-gemini` / `agy-3p`)

实测 `agy usage --json` 会暴露两个**相互独立**的 5 小时配额池：
- `gemini-5h`（Gemini Models 池）→ 对应 provider `agy-gemini`
- `3p-5h`（Claude and GPT models 池）→ 对应 provider `agy-3p`

执行流程：
1. **零消耗预检**：运行 `agy usage --json`，检查对应 `5h` bucket 是否已有未来的 `reset_time`。若已激活且未传 `--force`，直接跳过（`skipped_already_active`）。
2. **极简触发**：
   ```bash
   agy -p --disable-slash-commands --effort low --output-format json --print-timeout 60s --model <model> "Reply with OK only."
   ```
   - `agy-gemini` 默认建议选用轻量 Gemini 模型（可通过 `agy models` 查看本机当前可用模型名）。
   - `agy-3p` 需在配置中指定一个 Claude/GPT 轻量模型（例如 `claude-sonnet-5-5-low`）。
3. **精准回读**：触发完成后再读一次 `agy usage --json`，将服务端返回的精确 `reset_time` 写入本地日志。

### Claude Code (`claude`)

```bash
claude -p \
  --no-session-persistence \
  --tools "" \
  --strict-mcp-config \
  --system-prompt "Reply with OK only." \
  --effort low \
  --permission-prompts none \
  --output-format json \
  --model haiku \
  "OK"
```

关键省 token 与安全设计：
- `--tools ""` + `--strict-mcp-config`：清空全部内置工具与 MCP schema，把原本上万 token 的工具定义砍到接近 0。
- `--system-prompt "Reply with OK only."`：替换默认长系统提示词。
- `--no-session-persistence`：不在磁盘留下垃圾会话记录。
- **注意不传 `--bare`**：`--bare` 会跳过 macOS Keychain OAuth 凭据读取，导致订阅态认证失败。
- `--model haiku`：Claude 订阅的 5 小时会话窗口跨模型共享，用最轻模型起表成本最低（也可在 `config.json` 中改为 `null` 跟随默认模型）。

### Codex CLI (`codex`)

```bash
codex exec \
  --ephemeral \
  --skip-git-repo-check \
  --no-read-memories \
  --no-subagents \
  --ignore-rules \
  --effort low \
  --reasoning-summary none \
  --verbosity low \
  -s read-only \
  -C ~/.quota-warmup/sandbox \
  --json \
  "Reply with OK only."
```

关键设计：
- `--ephemeral`：不持久化线程文件到磁盘。
- `--no-read-memories` + `--no-subagents` + `--ignore-rules` + 空工作目录 `-C`：最小化输入上下文。
- 默认保留用户 `$CODEX_HOME/config.toml`（不传 `--ignore-user-config`），以免丢掉用户自配的代理或模型设置。

### 自定义平台 (`custom`)

在 `~/.quota-warmup/config.json` 中启用 `custom` 并填入 `command` 字符串数组，即可把任何支持非交互打印的 CLI（如 `gemini-cli`、`opencode` 等）纳入统一预热计划。
