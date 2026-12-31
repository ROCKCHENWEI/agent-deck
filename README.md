![Agent Deck — multi-agent control for macOS](docs/agent-deck.png)

[简体中文](README.zh-CN.md) · **English** · [Six-window test report](docs/validation.md) · [MIT](LICENSE)

# Agent Deck

Run Claude Code and Hermes side by side on macOS. Pick a provider, model and working directory for each window, then launch the group in cmux. Agent Deck reads your CC Switch cards without changing the global provider.

For example, give Claude Code a feature branch and Hermes a separate worktree for review. Keep both terminals interactive, focus either one by ID, and save the layout for tomorrow. Saved layouts omit the original task text.

| What you want to do | Where to start |
|---|---|
| Compare models on one task | Add a row per model in the desktop app or generate a plan with `acc matrix`. |
| Run multiple copies of one client | Choose a separate window or workspace per row. Each instance gets its own client profile. |
| Drive the group from Codex or a shell | Submit a JSON plan with `acc launch`. Track the returned IDs with `acc status`. |
| Resume a known conversation | Recover its session ID, then optionally enable the watchdog for that restored instance. |

The desktop interface and CLI messages are currently in Simplified Chinese. Codex can operate the CLI, but the manager also runs on its own.

## How a launch works

```mermaid
flowchart TD
    UI["macOS app"] --> A["acc · validate the plan"]
    CLI["Shell or Codex"] --> A
    C["CC Switch · read only"] -->|Card and model metadata| A
    A --> Q[("Local SQLite queue")]
    Q --> B["One bridge inside cmux"]
    B --> W["A dedicated worker per window"]
    C -->|Recheck binding at startup| W
    W --> CC["Claude Code · CLAUDE_CONFIG_DIR"]
    W --> H["Hermes · HERMES_HOME"]
    W -->|Heartbeat and state| Q
```

Each worker resolves its own credentials locally. The client talks directly to its configured endpoint. A running process confirms local liveness. Use a separate API probe to check the model ID reported by the endpoint.

## Quick start

Use macOS 13 or later with Xcode Command Line Tools, Swift and `/usr/bin/python3` (3.9+). Install cmux, CC Switch and the clients you plan to run. The CLI looks in `/usr/local/bin`, `/opt/homebrew/bin`, `~/.local/bin` and the cmux application bundle. The app expects cmux and CC Switch in `/Applications`.

1. In CC Switch, add at least one direct HTTPS provider card with a model ID and working credentials for the target client. Claude Code requires Anthropic Messages. Hermes supports `chat_completions`, `anthropic_messages` and `codex_responses`. The adapter reads `~/.cc-switch/cc-switch.db`.
2. Clone and build. The build makes a locally signed Mac app. For CLI-only use, skip the last two lines.

```sh
git clone https://github.com/ROCKCHENWEI/agent-deck.git
cd agent-deck
chmod +x acc
./acc catalog
bash build.sh
open "Agent Deck.app"
```

3. In a **spare cmux terminal** in the repository, run the following command and leave it open. If a bridge is already online, reuse it. The bridge runs inside cmux so you can keep `cmuxOnly`.

```sh
./acc bridge
```

4. In the app, open **窗口编排** (plan), select a model, choose an existing folder and click **核对启动清单** (review). Confirm the plan, handle any client trust prompts in the new window, and inspect **实例管理** (instances).

### CLI walkthrough

From a second terminal in the repository, preview a plan using your first available Claude Code card per provider family. Review every row before launching. Substitute `hermes` if needed.

```sh
./acc matrix --client claude --cwd "$PWD" > plan.local.json
./acc check plan.local.json
```

Change `cwd` per row before allowing concurrent writes. Use separate Git worktrees for concurrent edits. Once the plan is correct, launch it and check the returned instance IDs.

```sh
./acc launch plan.local.json
./acc status
./acc save "Review" plan.local.json
./acc load "Review"
```

Use `./acc focus JOB_ID` to return to a terminal or `./acc stop JOB_ID` to stop a managed instance. Closing the app leaves the clients running. Ctrl+C in the bridge stops new launches.

### Reproduce the six-window layout

[The example plan](six-windows.json) pairs both clients with GLM, Kimi and MiniMax. It contains provider names and six separate demo folders. Match the names and models to your local cards before use. For duplicate names, use the card identifier `key` and `revision` from `catalog`. These are routing metadata, never API secrets.

```sh
mkdir -p "$HOME"/AgentDeck-demo/window-{01,02,03,04,05,06}
cp six-windows.json six.local.json
./acc check six.local.json
```

- **GLM on Hermes** uses `glmAnthropic` to select the official Anthropic Messages route for an eligible GLM card.
- **Kimi on Claude Code** uses `kimiTokenAsKey` to pass the same card’s token as its API key. The probe removes the client-only `[1m]` suffix before comparing model IDs. The Hermes row uses its own card.
- Remove these overrides if your cards already use the appropriate settings. This template uses CLI overrides. To load it in the UI, use `./acc save "Six windows" six.local.json` and open **我的方案**.

Run `./acc launch six.local.json` for interactive clients. The optional `./acc verify six.local.json` opens separate diagnostic windows and sends billable API requests. Diagnostics and Hermes resume checks expect the Hermes environment at `~/.hermes/hermes-agent/venv/bin/python`. A probe cannot establish the server-side model of a later interactive request.

## Recovery

```mermaid
flowchart TD
    A["Watched session"] --> B{"Stopped by user or exited normally?"}
    B -->|Yes| C["Disable watch"]
    B -->|No| D{"Failure or lost heartbeat?"}
    D -->|No| A
    D -->|Yes| E{"Original process gone and bridge online?"}
    E -->|No or unknown| F["Wait without starting a duplicate"]
    E -->|Yes| G["Check profile, session, directory and route"]
    G -->|Valid| H["New job ID · resume original session"]
    G -->|Mismatch| I["Block recovery and inspect status"]
    H --> A
```

To restore a failed or stopped job, obtain its client session ID from the original profile’s Claude JSONL or Hermes session database. Create `recover.local.json` with the original job ID and session ID.

```json
[{"id":"REPLACE_WITH_JOB_ID","session":"REPLACE_WITH_SESSION_ID"}]
```

Run `./acc recover recover.local.json`. After the replacement is running, use `./acc watch-enable NEW_JOB_ID`. Only restored interactive instances with a bound history are eligible. Run `./acc watch-run` in a separate terminal if no watchdog is running. The build installs no background service. Use `./acc watch-disable NEW_JOB_ID` to stop watching without stopping the client.

The watchdog limits recovery to three attempts per ten minutes, at least 30 seconds apart. Optional `./acc guard-start` starts one dedicated bridge guard while the bridge is online. Keep cmux and the guard window open. Recovery reuses the profile and omits the initial task.

## Limits and local data

- Profiles separate client settings and histories. Processes still run as your macOS user and can access shared files. State lives in `~/Library/Application Support/AgentDeck/`.
- Never put secrets in task text, labels, URLs or shared plans. Queued tasks are stored locally and may appear in process arguments. Treat client histories and terminal captures as private.
- New plans default to no terminal control. Explicit `interactiveControl: true` enables targeted reads, one-line pastes and limited keys. Restored sessions enable this local channel. Only use it with trusted local programs.
- **In-flight recovery is experimental.** The [controlled test](docs/validation.md) used an explicitly started coordinator and a local tool with queryable, idempotent commits. An interrupted external action may already have succeeded. Check its status before retrying.

## Development

| Files | Responsibility |
|---|---|
| [App.swift](App.swift), [ui](ui) | Native macOS window and local WebKit interface |
| [acc](acc), [routes.py](routes.py) | Plans, queue, cmux workers, watchdog and provider binding |
| [interactive_relay.py](interactive_relay.py), [probe.py](probe.py) | Targeted terminal controls and API diagnostics |
| [inflight_tool.py](inflight_tool.py), [inflight_recovery.py](inflight_recovery.py) | Standalone recovery experiment with a local ledger |

```sh
/usr/bin/python3 -B -m unittest discover -s tests -v
node --check ui/deck.js
bash build.sh
codesign --verify --strict "Agent Deck.app"
```

The unit tests use temporary fixtures. Node is only needed for the JavaScript syntax check. With local cards configured, run `"Agent Deck.app/Contents/MacOS/AgentDeck" --check-ui` for a read-only UI check. Keep the resulting `preview.png` private.

[MIT License](LICENSE) · Copyright © 2026 WEI CHEN
