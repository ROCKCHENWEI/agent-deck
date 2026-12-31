![Agent Deck · macOS 多智能体窗口控制台](docs/agent-deck.png)

**简体中文** · [English](README.md) · [六窗实测报告](docs/validation.md) · [MIT 许可证](LICENSE)

# Agent Deck

在 macOS 上同时运行 Claude Code 和 Hermes。为每个窗口分别选择供应商、模型和工作目录，再用 cmux 启动整组会话。Agent Deck 只读访问 CC Switch 卡片，保留全局供应商设置。

例如，让 Claude Code 在功能分支上改代码，让 Hermes 在另一个 Git worktree 里做复核。两个终端都能继续交互，你可以按实例 ID 切回任一窗口，也可以保存布局供下次使用。保存方案时会移除初始任务，避免下次启动时重复执行。

| 使用场景 | 操作方式 |
|---|---|
| 对比不同模型 | 在桌面端逐行添加模型，或用 `acc matrix` 生成清单。 |
| 同一客户端多开 | 每行单独选择窗口或工作区。每个实例都有自己的客户端配置目录。 |
| 由 Codex 或脚本调度 | 用 `acc launch` 提交 JSON 清单，再用 `acc status` 核对实例。 |
| 接续已有对话 | 用原会话 ID 恢复历史，再按需为恢复后的实例开启监护。 |

桌面端和命令行提示目前使用简体中文。可以直接使用 Agent Deck，也可以让 Codex 操作命令行。

## 从清单到交互窗口

```mermaid
flowchart TD
    UI["macOS 桌面端"] --> A["acc 核对清单"]
    CLI["终端或 Codex"] --> A
    C["只读访问 CC Switch"] -->|卡片和模型信息| A
    A --> Q[("本机 SQLite 队列")]
    Q --> B["在 cmux 内运行一个桥接进程"]
    B --> W["每窗独立的工作进程"]
    C -->|启动时复核绑定| W
    W --> CC["Claude Code 独立配置目录"]
    W --> H["Hermes 独立配置目录"]
    W -->|回写心跳与状态| Q
```

工作进程在本机解析对应卡片的凭据，客户端直接连接所选服务。界面显示“运行中”只代表本机进程存活。需要确认接口返回的模型 ID 时，可单独运行 API 诊断。

## 快速开始

准备 macOS 13 或更高版本、Xcode 命令行工具、Swift 和 `/usr/bin/python3`（3.9 以上）。安装 cmux、CC Switch，以及要使用的客户端。工具会在 `/usr/local/bin`、`/opt/homebrew/bin`、`~/.local/bin` 和 cmux 应用包内查找命令。桌面端默认从 `/Applications` 打开 cmux 和 CC Switch。

1. 在 CC Switch 为目标客户端添加至少一张可直接连接的 HTTPS 卡片，填好模型 ID 与凭据。Claude Code 需要兼容 Anthropic Messages 的接口。Hermes 支持 `chat_completions`、`anthropic_messages` 和 `codex_responses`。适配器读取 `~/.cc-switch/cc-switch.db`。
2. 克隆仓库并构建本地签名的应用。只使用命令行时可跳过最后两行。

```sh
git clone https://github.com/ROCKCHENWEI/agent-deck.git
cd agent-deck
chmod +x acc
./acc catalog
bash build.sh
open "Agent Deck.app"
```

3. 在 **cmux 的空白终端**中进入仓库目录，执行以下命令并保留该终端。如果已有在线桥接，直接复用即可。桥接在 cmux 内运行，可保留 `cmuxOnly`。

```sh
./acc bridge
```

4. 在桌面端打开“窗口编排”，点选模型、选择已存在的目录，再点“核对启动清单”。提交后在新终端处理客户端的目录信任提示。切到“实例管理”检查运行状态。

### 命令行调度

在另一个终端进入仓库目录。下例为每个可用的供应商系列选取一张 Claude Code 卡片。也可以把 `claude` 换成 `hermes`。先预览并逐行检查。

```sh
./acc matrix --client claude --cwd "$PWD" > plan.local.json
./acc check plan.local.json
```

需要并行写文件时，应先修改各行的 `cwd`，为不同实例分配独立目录或 Git worktree。核对无误后再提交。

```sh
./acc launch plan.local.json
./acc status
./acc save "代码复核" plan.local.json
./acc load "代码复核"
```

用 `./acc focus 实例ID` 定位目标终端，用 `./acc stop 实例ID` 停止受管实例。关闭桌面端会保留已启动的客户端。在桥接终端按 Ctrl+C 可停止接收新请求。

### 复现六窗方案

[六窗清单](six-windows.json)将 Claude Code 和 Hermes 分别配对 GLM、Kimi、MiniMax。公开示例中使用卡片名称和六个不同的演示目录。请先将卡片名称和模型改为本机可用的值。存在重名卡片时，使用 `catalog` 返回的卡片标识 `key` 和版本 `revision`，切勿在清单中填写真实密钥。

```sh
mkdir -p "$HOME"/AgentDeck-demo/window-{01,02,03,04,05,06}
cp six-windows.json six.local.json
./acc check six.local.json
```

- **Hermes 的 GLM 卡片**使用 `glmAnthropic` 选用智谱官方 Anthropic Messages 线路，适用于符合条件的智谱卡片。
- **Claude Code 的 Kimi 卡片**使用 `kimiTokenAsKey`，从同一卡片的 Token 字段读取凭据并作为 API Key 使用。诊断时会移除客户端的 `[1m]` 后缀，再与返回的模型 ID 比对。Hermes 另用自己的卡片。
- 若本机卡片默认配置已经正确，可移除上述覆盖项。希望在桌面端载入示例时，运行 `./acc save "六窗" six.local.json`，再打开“我的方案”。

执行 `./acc launch six.local.json` 启动交互会话。可选的 `./acc verify six.local.json` 会另开诊断窗口并发出可能计费的 API 请求。诊断和 Hermes 恢复校验依赖 `~/.hermes/hermes-agent/venv/bin/python`。单次诊断结果不能证明后续每一轮交互实际使用的服务端模型。

## 会话恢复流程

```mermaid
flowchart TD
    A["监护已绑定的会话"] --> B{"用户停止或正常退出？"}
    B -->|是| C["关闭监护"]
    B -->|否| D{"异常退出或心跳超时？"}
    D -->|否| A
    D -->|是| E{"已确认原进程退出且桥接在线？"}
    E -->|否或无法确认| F["等待，避免重复启动"]
    E -->|是| G["核对配置目录、会话、工作目录和线路"]
    G -->|匹配| H["分配新实例 ID，恢复原会话"]
    G -->|不匹配| I["暂停恢复，检查状态"]
    H --> A
```

恢复已停止或失败的实例时，先从原配置目录的 Claude JSONL 或 Hermes 会话库核实会话 ID。新建 `recover.local.json`，填入原实例 ID 和原会话 ID。

```json
[{"id":"替换为原实例ID","session":"替换为原会话ID"}]
```

执行 `./acc recover recover.local.json`。等新实例正常运行后，用 `./acc watch-enable 新实例ID` 登记监护。仅已恢复且绑定原历史的交互实例可以登记。若监护服务尚未运行，在独立终端运行 `./acc watch-run` 并保持开启。构建脚本不会安装后台服务。用 `./acc watch-disable 新实例ID` 可以只关闭监护，保留客户端。

每次恢复尝试至少间隔 30 秒，十分钟内最多尝试三次。桥接在线时，可按需执行一次 `./acc guard-start` 启动专用桥接监护窗口。请保持 cmux 和监护窗口开启。会话恢复沿用原配置目录，省略原初始任务。

## 数据与使用边界

- 客户端的配置和历史分开保存，但进程仍以同一 macOS 用户身份运行，可以访问共享文件。本机状态位于 `~/Library/Application Support/AgentDeck/`。
- 不要在任务、标签、地址或共享清单里写入密钥。排队中的任务会保存在本机，启动时还可能出现在进程参数中。请妥善保管客户端历史和终端截图。
- 新建清单默认关闭终端控制。显式设置 `interactiveControl: true` 可启用定向读屏、粘贴单行文本和少量按键。恢复后的实例会启用该本机通道，仅应交给可信程序使用。
- **在途任务恢复仍是实验功能。** [受控测试](docs/validation.md)使用单独启动的协调器和可查询、可幂等提交的本地工具。外部操作中断时可能已经成功，应先查明结果再考虑重试。

## 项目结构与测试

| 文件 | 职责 |
|---|---|
| [App.swift](App.swift)、[ui](ui) | macOS 原生窗口和本地 WebKit 界面 |
| [acc](acc)、[routes.py](routes.py) | 清单、队列、cmux 工作进程、监护与供应商绑定 |
| [interactive_relay.py](interactive_relay.py)、[probe.py](probe.py) | 定向终端控制和 API 诊断 |
| [inflight_tool.py](inflight_tool.py)、[inflight_recovery.py](inflight_recovery.py) | 使用本地账本的独立故障恢复实验 |

```sh
/usr/bin/python3 -B -m unittest discover -s tests -v
node --check ui/deck.js
bash build.sh
codesign --verify --strict "Agent Deck.app"
```

单元测试使用临时数据，只有 JavaScript 语法检查需要 Node。配置好本机卡片后，运行 `"Agent Deck.app/Contents/MacOS/AgentDeck" --check-ui` 进行只读界面自检。生成的 `preview.png` 可能含本机信息，请勿公开。

[MIT 许可证](LICENSE) · Copyright © 2026 WEI CHEN
