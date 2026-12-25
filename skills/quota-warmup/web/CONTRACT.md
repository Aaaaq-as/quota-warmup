# Quota Warmup Web UI — 视觉美化契约（给 GPT 小姐）

本文档定义了 `skills/quota-warmup/web/` 中 **逻辑层（Gemini 负责）** 与 **视觉表面层（GPT 负责）** 的清晰边界。

## 1. 文件分工（严格边界）

- **你完全负责并可自由重设计的文件**：
  - `skills/quota-warmup/web/styles.css`（可彻底重写，字体、色板、玻璃/卡片/拟物/时钟美学、暗色/亮色主题、动效、响应式布局全权交给你）
  - `skills/quota-warmup/web/index.html`（可自由重构排版结构、增加 SVG 装饰/图标、优化中文文案与层级，只需保留下方列出的 `data-qw-*` 与 `<datalist id>` 锚点即可）
  - 如需静态 SVG / 图标文件，可新建放在 `skills/quota-warmup/web/assets/` 下（后端会自动静态托管）
- **请勿修改的文件（由 Gemini 维护）**：
  - `skills/quota-warmup/web/app.js`
  - `skills/quota-warmup/scripts/quota_warmup_server.py`
  - `skills/quota-warmup/scripts/quota_warmup.py`
  - **禁止引入需要 `npm install` / 打包构建的框架**（必须保持零构建依赖，纯 HTML + CSS + 原生浏览器即可打开；允许使用可选外部字体或纯本地优雅字体栈，建议在离线环境下也能好看）

## 2. 必须保留的 DOM 契约（`app.js` 全部通过 `data-qw-*` 绑定）

### A. 实时输出展示节点（`data-qw-out="<key>"`）
`app.js` 会把文本写入所有匹配节点的 `textContent`（可重复出现多处）：
- `wake_time` / `wake_days_human`（Mac 建议唤醒时刻与星期）
- `trigger_time` / `trigger_days_human`（预热激活时刻与星期）
- `work_start` / `window_hours`（开工时刻与窗口时长）
- `refresh_target` / `round2_end`（刷新时刻与第二轮结束时刻）
- `round1_summary`（一句话解释首轮可用缓冲）
- `config_state` / `config_path` / `env_os` / `env_tz`（`config_state` 与 `save-config` 按钮还会随表单修改同步更新 `data-dirty="true|false"`）
- `launchd_status` / `power_status` / `existing_pmset`
- `schedule_target_path` / `quota_checked_at`

### B. 表单输入与切换控件
- 计算模式按钮：`data-qw-mode="buffer" | "refresh" | "trigger"`（激活时自动设置 `data-active="true"` 与 `aria-pressed="true"`）
- 对应显隐区域：`data-qw-mode-panel="buffer" | "refresh" | "trigger"`（`app.js` 切换 `hidden` 与 `data-visible`）
- 输入框 `data-qw-input="<name>"`：
  - `work_start` (`type="time"`), `buffer_minutes` (`number`), `refresh_at` (`time`), `trigger_at` (`time`)
  - `window_hours` (`number`), `safety_offset_minutes` (`number`), `wake_lead_minutes` (`number`)
  - `wait_network_seconds` (`number`), `debounce_minutes` (`number`), `timezone` (`text`)
  - `force_run` (`checkbox`)
- 星期按钮：`data-qw-day="0..6"`（`0`=周日, `1..6`=周一..周六；激活时 `data-active="true"`）
- 星期快捷预设：`data-qw-day-preset="daily" | "weekdays" | "weekends"`

### C. AI 平台卡片
每个平台容器带 `data-qw-provider="agy-gemini" | "agy-3p" | "claude" | "codex"`（`app.js` 会同步设置 `data-enabled="true|false"` 和 `data-installed="true|false"`）：
- 内部字段：`data-qw-field="enabled"` (`checkbox`), `data-qw-field="model"` (`text`), `data-qw-field="effort"` (`select`)
- 仅 `agy-gemini` / `agy-3p` 额外支持：`data-qw-field="skip_if_active"` (`checkbox`), `data-qw-field="verify_after"` (`checkbox`)
- CLI 探测路径展示：`data-qw-provider-bin`
- 模型补全列表：`<datalist id="qw-models-gemini">` 与 `<datalist id="qw-models-3p">`

### D. 状态徽章、时间轴与动态容器
- 徽章：`data-qw-launchd-badge`（`data-state="active|idle"`）、`data-qw-cli-badge="agy"|"claude"|"codex"`（`data-installed="true|false"`）
- 24 小时时间轴容器：`data-qw-timeline-track`
  - `app.js` 会在里面生成 `.qw-seg`（`qw-seg--round1` / `qw-seg--overlap` / `qw-seg--round2`，带 CSS 变量 `--start` 和 `--width`）以及 `.qw-pin`（`qw-pin--trigger` / `qw-pin--work` / `qw-pin--refresh`，带 `--pos`）
- 告警列表：`data-qw-warnings`（无告警时 `data-empty="true"`，每条为 `.qw-warning-item`）
- `data-qw-lang-switch` / `data-qw-lang="en"|"zh"`：顶栏左上角中英双语切换键（默认英文，`localStorage` 记忆并触发 `qw:lang-changed` 事件）
- 丝滑滚轮选择器：`data-qw-wheel="time"|"buffer"` + `data-qw-target="<input_name>"`（底层同步至 `<input type="hidden" data-qw-input="...">`）
- 动态晨曦 Hero：`.hero[data-sky-phase="night|dawn|day|dusk"]`（随 `qw:plan-updated` 更新 CSS 变量 `--sun-x`、`--sun-y`、`--sun-op`、`--stars-op`、`--night-op`、`--day-op`、`--dusk-op`、`--birds-op`）
- 实时额度：`data-qw-quota-loading`、`data-qw-quota-list`（生成 `.qw-quota-card[data-bucket-id][data-source][data-precision][data-active]` 带 `--pct`、`.qw-quota-tag[data-precision="live|snapshot|estimated"]`、`.qw-quota-bar-fill`、`.qw-quota-countdown`）
- 干跑/实测结果：`data-qw-run-results`（生成 `.qw-result-item[data-status]` + `.qw-status-pill[data-status]`）
- 历史记录：`data-qw-history-list`（生成 `.qw-history-row[data-status]`）
- 定时配置预览：`data-qw-backend-tab="launchd"|"antigravity-sidecar"|"cron"`、`data-qw-schedule-code`、`data-qw-schedule-note`
- `pmset` 命令：`data-qw-cmd="pmset_enable"|"pmset_wakeorpoweron"|"pmset_cancel"` 与对应复制按钮 `data-qw-copy="..."`
- 按钮动作 `data-qw-action`：`save-config`、`dry-run`、`real-run`、`refresh-quota`、`install-schedule`、`uninstall-schedule`、`copy-schedule`
- Toast 容器：`data-qw-toast-stack`（生成 `.qw-toast[data-tone="ok|info|warn|error"]`）

### E. 可选事件钩子（如果你想做 SVG 环形时钟或更酷的纯视觉动效）
无需改 `app.js`，若需要可在页面尾加纯视觉小脚本监听：
- `window.addEventListener("qw:plan-updated", (e) => { const { plan, timeline } = e.detail; ... })`
- `window.addEventListener("qw:quota-updated", (e) => { ... })`
- `window.QuotaWarmupUI.getState()` 可读取当前最新数据快照。

## 3. 本地实时预览方式

```bash
cd quota-warmup
python3 skills/quota-warmup/scripts/quota_warmup.py ui --port 18765
```
打开 `http://127.0.0.1:18765/` 即可实时预览（静态文件开启了 `Cache-Control: no-store`，改完 CSS/HTML 直接刷新浏览器立即可见）。
