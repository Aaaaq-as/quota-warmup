# macOS 睡眠、合盖与 `pmset` 定时唤醒指南

在 macOS 上，如果早上预热时间（例如 `07:02`）Mac 处于睡眠状态，**单靠 `launchd` 是不会把睡眠中的 Mac 叫醒的**——`StartCalendarInterval` 会在你 11:00 打开电脑时才补跑，错峰预热就失效了。

要让睡眠中的 Mac 准点跑完极简预热，需要配合 macOS 原生的 `pmset repeat wake`。

## 1. 工作时序设计

```text
07:00:00  pmset repeat wake 唤醒 Mac（DarkWake，不亮屏或短暂唤醒）
07:00~02  Wi-Fi 重新关联、DHCP/DNS 恢复
07:02:00  launchd 启动 quota_warmup.py run
          -> wait_for_network() 最多等待 45s 确认外网畅通
          -> 执行极简 token 预热，写入 ~/.quota-warmup/logs/history.jsonl
          -> 耗时约 3~15 秒，完成后 Mac 按系统空闲策略自动回到睡眠
11:00:00  用户起床打开电脑 -> 运行 status 一眼确认今早 07:02 已成功起表，12:02 准时刷新！
```

## 2. 常用 `pmset` 命令

可通过 `python3 scripts/quota_warmup.py wake` 自动生成匹配当前作息的精确命令。

- **查看当前计划**（执行设置前务必先查，避免覆盖已有计划）：
  ```bash
  pmset -g sched
  ```
- **每天 07:00 唤醒**（`M`=周一 `T`=周二 `W`=周三 `R`=周四 `F`=周五 `S`=周六 `U`=周日）：
  ```bash
  sudo pmset repeat wake MTWRFSU 07:00:00
  ```
- **仅工作日 07:00 唤醒**：
  ```bash
  sudo pmset repeat wake MTWRF 07:00:00
  ```
- **如果电脑夜间完全关机，想自动开机**：
  ```bash
  sudo pmset repeat wakeorpoweron MTWRFSU 07:00:00
  ```
- **取消全部重复唤醒计划**：
  ```bash
  sudo pmset repeat cancel
  ```

## 3. 硬件与系统实测注意事项

1. **插电是关键**：
   - 台式机（Mac mini / Mac Studio / iMac）常年接电源，配合 `pmset repeat wake` 最稳。
   - 笔记本（MacBook Air / Pro）在**接通电源**时，即使合盖也能在 DarkWake 状态下联网并运行 `launchd` 任务；但在**纯电池 + 合盖**状态下，macOS 为省电往往会延迟或跳过网络唤醒。
2. **仅支持单条重复规则**：
   - macOS 的 `pmset repeat` 全系统只能保存一条重复计划。如果 `pmset -g sched` 里已经有别的重要计划，请先评估后再替换。
3. **FileVault 磁盘加密与关机状态**：
   - `wake`（从睡眠唤醒）不需要重新解锁 FileVault，用户态 `LaunchAgent` 可以正常读取 Keychain 凭据并发起 CLI 请求。
   - 如果电脑处于**完全关机**状态并开启了 FileVault，`wakeorpoweron` 开机后会停在开机解密密码界面，用户态 `LaunchAgent` 不会运行。因此建议夜间保持「睡眠 + 插电」而非完全关机。
4. **验证唤醒后的实际执行情况**：
   - 次日起床运行 `python3 scripts/quota_warmup.py status` 查看 `~/.quota-warmup/logs/history.jsonl`。
   - 如发现未触发或报错，检查：
     - `~/.quota-warmup/logs/launchd.stdout.log`
     - `~/.quota-warmup/logs/launchd.stderr.log`
     - `pmset -g log | grep -i wake | tail -n 20`
