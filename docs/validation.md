# Six-window recovery test · 六窗恢复实测

[English guide](../README.md) · [中文指南](../README.zh-CN.md)

**2026-12-31 · macOS · 6/6 sessions recovered automatically in approximately 113 seconds.**

All six interactive clients were interrupted in one batch while a local test tool was still running. Three tools paused before committing. The other three had committed but had yet to return a receipt. The watchdog and the explicitly started test coordinator were both running before interruption.

本次在同一批六个交互窗口中断客户端和本地测试工具。三窗在提交前暂停，另三窗已经提交但客户端尚无回执。中断前监护与测试协调器均已启动。约 113 秒内，六窗均自动恢复并交回结果。

| Window 窗口 | Client 客户端 | Model 配置模型 | Cut point 中断点 | Attempts 尝试 | Commits 提交 | Raw receipts 原始回执 | Raw finals 原始输出 | Collected 收集 | Manual 人工 |
|---|---|---|---|---:|---:|---:|---:|---:|---:|
| 01 | Claude Code | glm-5.4 | Before 提交前 | 2 | 1 | 1 | 1 | 1 | 0 |
| 02 | Hermes | glm-5.1 | After 提交后 | 2 | 1 | 1 | 1 | 1 | 0 |
| 03 | Claude Code | k3.2-flash[1m] | Before 提交前 | 2 | 1 | 1 | 1 | 1 | 0 |
| 04 | Hermes | k3.2-flash | After 提交后 | 2 | 1 | 1 | 1 | 1 | 0 |
| 05 | Claude Code | MiniMax-M4 | After 提交后 | 2 | 1 | 1 | 1 | 1 | 0 |
| 06 | Hermes | MiniMax-M3 | Before 提交前 | 2 | 1 | 1 | 1 | 1 | 0 |

## How to read the result · 如何解读

Each client made two attempts. The first was interrupted, the second completed a pending operation or retrieved a cached result. The local tool uses an exclusive lock, a unique operation ID and a SQLite transaction. We counted raw receipts and complete final results separately from the deduplicated collection table.

每个客户端都尝试了两次。首次中断，第二次完成待提交操作或读取已提交结果。工具使用排他锁、唯一操作 ID 和 SQLite 事务。工具原始回执、助手完整结果出现次数和去重收集数量分别统计。

```mermaid
flowchart TD
    A["Interrupt at a verified barrier · 在同步点中断"] --> B["Resume original session · 恢复原会话"]
    B --> C{"Known local operation and lock free? · 本地操作已核实且锁已释放？"}
    C -->|No| D["Wait or investigate · 等待或核查"]
    C -->|Yes| E{"Commit recorded? · 已提交？"}
    E -->|No| F["Finish pending operation · 完成待提交操作"]
    E -->|Yes| G["Reuse stored result · 复用已提交结果"]
    F --> H["Count raw outputs · 核对原始输出"]
    G --> H
    H --> I["Collect by operation ID · 按操作 ID 收集"]
```

## What changed · 修复经过

Early runs required manual help in windows 01 and 02. In a subsequent full batch, window 02 executed both its original lookup and a second recovery command. That produced **three attempts, one commit, two receipts and two final results**. The coordinator now rechecks history before sending a continuation. For a committed Hermes operation it checks the journal and original command and asks for the cached result without supplying a second command. The table reports a fresh six-window run after the fix.

早期试验中，01、02 需要人工介入。随后一次整批测试里，02 既执行原查询，又执行了恢复指令中的另一条命令，出现 **3 次尝试、1 次提交、2 条回执和 2 次最终结果**。协调器现会在投递前复查历史。针对已提交的 Hermes 操作，先核对账本和原命令，随后只请求缓存结果。上表全部取自修复后的新一批六窗实测。

## What we checked · 验证边界

- **Continuity.** Original session IDs, profile roots, working directories, providers and client-side model records matched. Each window recalled five private values without using tools. All 30 matched, with zero observed foreign markers. The two Kimi clients had separate profiles and cards.
- **Evidence.** Client logs and process arguments show local model selection. Separate API probes do not prove which server model handled every interactive turn.
- **Scope.** Only the idempotent local tool was tested. External writes, unqueryable effects and uncertain task delivery require independent checks. The desktop app does not automatically replay arbitrary tasks.

- **连续性。** 原会话 ID、配置目录、工作目录、供应商与客户端模型记录均匹配。每窗在不调用工具的情况下回忆五个私有值，30 项全部正确，未发现其他窗口标记。两个 Kimi 客户端使用独立配置和卡片。
- **证据来源。** 模型信息来自客户端记录与进程参数。独立 API 诊断不能证明每轮交互实际使用的服务端模型。
- **适用范围。** 仅验证本地幂等测试工具。外部写入、不可查询的副作用及投递状态不明的任务需另行核对。桌面端不会自动重放任意任务。

## Local checks · 本地检查

```sh
/usr/bin/python3 -B -m unittest discover -s tests -v
```

The 36 local tests use fixtures and do not run the live six-window experiment. The public repository omits session transcripts, machine-specific identifiers, credentials, runtime databases and the live process interruption harness.

36 项本地测试使用临时数据，不会触发真实六窗中断实验。公开仓库不包含会话原文、设备特定标识、凭据、运行数据库和中断真实进程的脚本。
