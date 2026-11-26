# Antigravity Telegram Bot 🤖

[繁體中文](README.md) | **English**

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://python.org)
[![Telegram](https://img.shields.io/badge/Telegram-Bot%20API-blue.svg)](https://core.telegram.org/bots/api)
[![Google Antigravity](https://img.shields.io/badge/Antigravity-Agent%202.0-orange.svg)](https://antigravity.google)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Remotely command and chat with your **Google Antigravity Agent & Gemini** right from Telegram on your phone, desktop, or any device.  
Re-architected with inspiration from [NousResearch Hermes Agent](https://github.com/nousresearch/hermes-agent) Telegram gateway platform, providing industrial-grade network resilience, MarkdownV2 formatting engine, multimodal ingestion (photos, voice, files), smart inbound batching, and interactive UI components.

---

## ✨ Key Features & Architecture Highlights

### 1. 🛡️ Industrial-Grade MarkdownV2 & Fallback Engine (`formatter.py`)
- **GFM Table Conversion**: Automatically transforms GitHub Markdown pipe tables (`| col | col |`) into clean, mobile-friendly bulleted list cards.
- **Code Block Boundary Integrity**: When splitting messages over the 4096-character limit, automatically closes open fences ` ``` ` at the boundary and re-opens them with the correct syntax highlighting tag on the next chunk.
- **Graceful Fallback**: If Telegram API returns a Markdown parse error due to special characters, automatically strips formatting markers and resends as clean Plain Text, guaranteeing **100% message delivery without drops**.

### 2. ⚡ Inbound Debouncing & Message Batching
- **Long Text Aggregation**: Seamlessly aggregates split message chunks sent in rapid succession by Telegram clients when pasting massive prompts.
- **Photo Album & Burst Batching**: Automatically groups Telegram photo albums (`media_group_id`) and rapid photo bursts into a single turn for multimodal analysis.

### 3. 🎙️ Comprehensive Multimodal Support (`media_handler.py`)
- 📸 **Photos & Albums**: Downloads high-res photos to local cache for Gemini Vision processing.
- 🎙️ **Voice Notes**: Supports Telegram `.ogg` voice notes for audio comprehension and voice interaction.
- 📁 **Files & Documents**: Supports Python scripts, PDFs, JSON, CSVs, logs, etc., enabling direct codebase inspection and debugging.
- 📍 **Location Pins**: Recognizes and parses shared GPS coordinates and venues.
- 📤 **Outbound Media Delivery**: Detects generated plots, images, or exported files from agent responses and sends them natively as Telegram photos or documents.

### 4. 🎛️ Interactive UI & Real-Time Progress
- **Paginated `/model` Selector**: Clickable inline keyboard buttons to switch instantly between Gemini 4 Neon / Hydrogen / Argon, Gemini 3.8 Flash, Claude Opus/Sonnet 5.5, and local OpenCode models.
- **Live Progress Updates**: Continuous typing heartbeat with dynamic status editing reflecting tools (🔧 Tool execution, 🔍 Search, 📄 File read/write, 🧠 Thinking), accompanied by an instant **🛑 Cancel** button.

### 5. 🧠 Persistent Local Memory System (Hermes Agent Architecture)
- **Dual-Store Architecture**: Compatible with Hermes Agent, managing `USER.md` (communication habits, preferences, rules) and `MEMORY.md` (server IPs, credentials, ports, architectural decisions) delimited by `§`.
- **Crash-Resilient State Persistence**: Active session IDs, model selections, and token counters are atomically persisted to disk. Reboots or network drops will **never wipe conversation context**.
- **Continual Listening & Runtime Extractor**: Actively listens to Telegram chats and monitors execution outcomes to extract and store durable facts and guidelines.
- **Frozen Snapshot Pattern**: Inject memories (USER.md + MEMORY.md + latest SESSIONS.md summary) at session start without disturbing LLM prefix caching, conserving tokens while preserving recall.
- **Write Validation Gate (v1.1)**: Every entry carries `[date · auto|manual]` metadata; bidirectional containment dedup (an entry fully covered by a newer one is updated in place); on label conflicts, automatic extractor writes are skipped (model guesses never overwrite curated facts) while manual `/memory add` wins as user authority.
- **Rotating Multi-Generation Backups**: 5 rotating `.bak` generations (`.bak` → `.bak.4`) are taken right before every write for instant rollback; when the 30KB cap is exceeded, eviction is value-based (auto before manual, older before newer) instead of blindly dropping the oldest.

### 6. 🌐 Network Resilience & Proxy Support
- Supports HTTP, HTTPS, and SOCKS5 proxies (`PROXY_URL`).
- Automatic connection pool drainage and exponential backoff retry during Mac sleep/wake cycles, WiFi switches, or network interruptions.

### 7. 🔒 Strict Telegram ID Whitelist & Binding
- **Security Isolation**: Only users explicitly bound in `ALLOWED_USER_IDS` or `TELEGRAM_ALLOWED_USERS` can interact with the bot.
- **Unauthorized Interception**: Unregistered senders are immediately blocked from consuming LLM calls or executing commands, receiving an unauthorized alert showing their user ID.
- **Dynamic Binding CLI**: Add or remove authorized Telegram IDs anytime via `agy-gateway bind <id>` and `agy-gateway unbind <id>`.

### 8. 💻 Dual-Backend Architecture: Antigravity + Local OpenCode (`opencode_runner.py`)
- **Local OpenCode Models**: Runs local models via `opencode run --format json` in non-interactive mode, streaming NDJSON events for real-time tool-call progress and token accounting — never relying on the global `opencode.json` default (which may point at a dead proxy).
- **Seamless Session Continuity**: Per-user OpenCode session IDs are persisted (`opencode run -s <id>`), so conversation context survives restarts.
- **Auto-Fallback**: When the Antigravity backend fails, execution automatically falls back to local OpenCode; the status card labels the actual serving backend (⚡ Antigravity / 💻 Local OpenCode / 🔁 OpenCode Fallback).
- **One-Click Switching**: The `/model` picker includes a dedicated (OC) local-model section — tap to switch backends instantly.
- **Cross-Backend Memory Continuity (Context Handoff)**: Switching models/backends **no longer wipes the conversation** — both native sessions are preserved and resume when you switch back; a rolling transcript automatically injects the other backend's recent turns into the new backend, so switching models due to quota exhaustion never loses memory.

### 9. 📝 Mid-Run Correction Steering
- **Instant Corrections**: Send a text message while a task is running and the bot **immediately cancels the current execution**, then re-runs with the original task plus all corrections merged — no waiting for the first run to finish.
- **Multiple Corrections**: Corrections accumulate in chronological order; the final output is **a single answer integrating every input**, with newer corrections taking precedence on conflicts.
- **Silent Re-runs**: Deliberate terminations (correction steering or `/cancel`) are recognized as cancellations instead of surfacing a spurious `Exit Code: -15` failure message.
- **Command-Level Control**: `/steer <text>` discards accumulated corrections and restarts with a fresh instruction; `/cancel` and `/reset` also clear correction state.

### 10. ⏱️ 1-Minute Watchdog & Auto-Reconnect Recovery
- **Continuous Health Probing**: Periodically checks process liveness and tests Telegram API connectivity every 60 seconds (`watchdog.py`).
- **Automatic Reconnection**: Automatically detects broken connections, hung loops, or DNS/network transitions, triggering a graceful service restart to restore communication.
- **Unified Management CLI `agy-gateway`**: Complete operational command suite (`status`, `start`, `stop`, `restart`, `check`, `logs`), packaged with ready-to-use macOS LaunchAgent and Linux Systemd templates for persistent 24/7 background operation.

### 11. 🧠 Unfolded Thinking Process & Structured CoT
- **Full Traditional Chinese Reasoning**: Mandates agent Chain-of-Thought (thinking) to reason in Traditional Chinese for deep requirements analysis and architectural planning, backed by a realtime translation fallback.
- **Zero Folding**: Completely eliminates collapsible quote blocks (`**>`) and HTML `<details>` elements. The thought process is displayed fully unfolded and flat on screen.
- **Deduplicated 3-Section Synthesis**: Strips internal protocol boilerplate (e.g. task state updates, tool code artifacts) and redundant intent restatements, synthesizing multi-step reasoning into:
  - 📋 **[Requirements & Planning]**: Initial goal analysis and architectural approach.
  - 🔍 **[Key Findings & Discoveries]**: Concrete discoveries made during tool executions.
  - 🎯 **[Conclusions & Next Actions]**: Final technical decisions guiding the response.
- **Single Exposure (No Duplication)**: Elegantly presented inside the execution status card (expanded up to 1,500 chars) while keeping the final reply clean, eliminating redundant double-printing on the same screen.

### 12. 🧩 Native Antigravity Workflow & Reasoning Suite (`workflow_commands.py`)
- **Planning & Requirements Analysis**:
  - `/plan <requirement>`: Generates an Implementation Plan artifact analyzing current codebase state, architectural choices, step-by-step roadmap, and verification invariants before modifying any code.
  - `/grill-me` (alias `/grill`): Activates Architecture Interviewer mode, asking 3-5 critical edge-case probing questions before implementation.
- **Autonomous Goals & Deep Reasoning**:
  - `/goal <target>`: Autonomous perseverance mode, running and self-debugging until the final objective is 100% completed without bothering the user at every step.
  - `/boost <task>`: Enables deep thinking loop specifically targeted at race conditions, tricky bugs, and complex algorithms.
  - `/teamwork <task>`: Launches a collaborative multi-agent squad suited for repository-wide refactors and long-running tasks.
- **Tooling & Skill Management**:
  - `/skills [name]`: Scans and parses builtin, global, and workspace Agent Skills (`SKILL.md` frontmatter) with browsing and detailed inspect views.
  - `/btw <question>`: Side-channel question asked in the background without blocking the primary task.
  - `/browser <url/task>`: Dispatches a sandboxed browser agent for live web research or UI rendering verification.
  - `/diff`: Instantly views uncommitted Git workspace diffs and statistics.
  - `/schedule <time> <cmd>`: Sets one-shot countdown timers or background recurring schedules.

### 13. 🎓 `/learn` Reflection & Dual-Track Continuous Auto-Learning (`learner.py`)
- **Antigravity Native `/learn` Protocol**: Analyzes recent turns, user corrections, and breakthroughs for root-cause synthesis.
- **Tri-State Memory Persistence**:
  - 🛡️ **Hardline Rule / Policy**: Compiled into `policies/*.json` and injected as top-priority constraints into subsequent sessions.
  - 👤 **User Preference**: Appended to `USER.md` to sync naming conventions and communication habits.
  - 🖥️ **System Fact**: Appended to `MEMORY.md` to store server endpoints, ports, and environment specs.
- **Dual-Track Autonomous Evolution**:
  - **Track 1 (Instant Fallback)**: Fast regex detector captures user correction signals on task completion.
  - **Track 2 (Deep Background Reviewer)**: Non-blocking asynchronous Reviewer LLM analyzes failure-to-success deltas and compiles structured policies.

### 14. 🛡️ Autonomous Completion Guard & Lifecycle Recovery
- **Eliminate "Async Hallucination"**: Forbids future-tense promises (e.g. "I will complete this later in background") that cause the agent to stop calling tools and terminate the CLI early. Mandates continuous tool execution to full completion in the active turn.
- **Prevent Self-Kill Restarts**: Forbids the agent from executing `restart.sh` or `kickstart` mid-turn, preventing severed parent-child IPC pipes.
- **Watchdog Busy Lock**: Watchdog checks `is_agent_active()` and active task marker to prevent killing long-running agent tasks.
- **Crash & Interruption Recovery Alert**: Bot detects orphaned tasks upon startup after system reboots or crashes, instantly pushing an alert card with task preview to Telegram.

### 15. 📦 >1M Token Auto-Compaction & Seamless Work Continuation (`agent_runner.py` / `opencode_runner.py`)
- **Three-Layer Autonomous Compaction Loop (enabled by default at 1,000,000 tokens)**:
  - **Pre-turn Auto-Compaction**: Before starting a turn, if cumulative session tokens hit `AUTO_COMPACT_THRESHOLD`, the bot extracts structured checkpoint memory, opens a fresh lightweight session, and immediately executes the request with injected summary context (zero wasted confirmation turns).
  - **Mid-turn Tool-Safe Yield & Resume**: Streams live per-step `step_update.usage` (deduplicated by `step_index`). Once cumulative tokens exceed 1M or single-step context window reaches `AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD` (default `850,000`), waits for in-flight tools to commit cleanly before yielding (never interrupts if the final `result` already completes naturally), compacts state, and resumes unfinished work seamlessly (up to `AUTO_COMPACT_MAX_CONTINUATIONS=5` consecutive continuations per task).
  - **Reactive Context-Overflow Rescue**: Intercepts `context_length_exceeded`, `prompt is too long`, and `413` (explicitly excluding `429` rate limits), reconstructs the live breakpoint from on-disk `transcript.jsonl`, `task_state.md`, and `SESSIONS.md`, resets the session, and resumes automatically.
- **Observability & Isolation**: `/usage`, `/status`, and reply footers report auto-compaction thresholds and counts; injected compaction wrappers are strictly isolated from `auto_learn_from_turn`, `monitor_and_extract`, and rolling transcripts.
- **One-Command Self-Update (`/update`)**: Pulls the latest GitHub release directly from Telegram and reloads cleanly.

---

## 📁 Repository Structure

```
tg-antigravity-bot/
├── bot.py                  # Main entry point, Telegram update router & turn pipeline
├── config.py               # Environment settings, auto-compact thresholds & auth checks
├── memory_manager.py       # Local dual-store persistent memory (USER.md / MEMORY.md) & listener
├── session_store.py        # Crash-resilient state persistence engine (atomic JSON serialization)
├── formatter.py            # MarkdownV2 converter, GFM table wrapper & code-aware chunking
├── agent_runner.py         # agy CLI runner, live token monitor, >1M auto-compaction & resume
├── opencode_runner.py      # Local OpenCode backend: NDJSON streaming, overflow rescue & fallback
├── workflow_commands.py    # Native workflow & reasoning suite + /update self-updater
├── learner.py              # Antigravity /learn protocol & dual-track continuous learning engine
├── media_handler.py        # Photo/video/voice/file download cache & outbound media detection
├── ui_components.py        # Model selector inline keyboards, status, compaction progress & help
├── policy_store.py         # Reads and injects standing rules (hand-written and /learn-compiled)
├── watchdog.py             # 60s guard: liveness, active-task busy lock & verified restart
├── test_*.py               # Acceptance test suite (10 test suites, 200+ checks 100% passing)
├── requirements.txt        # Python package dependencies
├── .env.example            # Configuration template
├── README.md               # Traditional Chinese documentation
├── README_EN.md            # English documentation
└── LICENSE                 # MIT License
```

---

## 🚀 Quick Start

### 1. Create a Telegram Bot
1. Search [@BotFather](https://t.me/BotFather) on Telegram
2. Send `/newbot`, follow the instructions, and obtain your **Bot Token**

### 2. Clone & Install Dependencies

```bash
git clone https://github.com/whypuss/agy-telegram-bot.git
cd agy-telegram-bot

# Set up virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Configure Environment

```bash
cp .env.example .env
```

Edit `.env`:

```env
TELEGRAM_BOT_TOKEN=123456789:ABC-DEF1234ghIkl-zyx57W2v1u123ew11
ALLOWED_USER_IDS=                           # Leave blank initially, get in Step 4
PROXY_URL=                                  # Optional: http://127.0.0.1:7890 or socks5://127.0.0.1:1080

# >1M Token Auto-Compaction & Seamless Continuation (enabled by default)
AUTO_COMPACT_ENABLED=true                   # Auto-compact and resume unfinished work on threshold/overflow
AUTO_COMPACT_THRESHOLD=1000000              # Cumulative session token trigger threshold (default: 1M)
AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD=850000 # Single-step live context window safety ceiling (default: 850k)
AUTO_COMPACT_MAX_CONTINUATIONS=5            # Max consecutive auto-compaction continuations per task

# Local OpenCode backend (optional: enables local models & auto-fallback)
ENABLE_OPENCODE_FALLBACK=true               # Auto-retry with local OpenCode when Antigravity fails
OPENCODE_PATH=                              # Path to opencode executable (auto-detect if blank)
OPENCODE_MODEL=sensenova/deepseek-v4-flash  # Local default / fallback model
OPENCODE_TIMEOUT=600                        # Local execution timeout (seconds)
```

### 4. Start & Authorize Your User ID

```bash
python bot.py
```

1. Open Telegram, search for your Bot, and send `/start`
2. The bot will respond with your **User ID**
3. Fill your User ID into `.env` (e.g. `ALLOWED_USER_IDS=1120349178`)
4. Restart the bot to lock access exclusively to authorized users!

---

## 📖 Commands

### 🕹️ Core Session & Control
| Command | Description |
|---|---|
| `/start` | Welcome screen, view User ID and quick start guide |
| `/usage` | 📊 View session, turn, auto-compaction threshold progress, and lifetime token statistics |
| `/model` | Open interactive button menu to switch AI models with pagination (including Gemini 4 Neon & local OpenCode models) |
| `/memory` or `/mem` | 🧠 View, search, and manage local persistent memories (`USER.md` / `MEMORY.md`) |
| `/compact` | 📦 Manually compact conversation history now (also runs automatically with seamless resume at >1M tokens) |
| `/reset` or `/new` | 🔄 Reset conversation memory and start a fresh session |
| `/status` | 📈 View agent health, token usage, auto-compaction settings, active model, session ID, workspace, and uptime |
| `/cancel` or `/stop` | 🛑 Abort a long-running agent turn immediately |
| `/steer <text>` | 🔄 Abort the current task, discard accumulated corrections, and restart with a new instruction |
| `/update` | ⬆️ Pull latest updates from GitHub and reload the bot cleanly |
| `/clear` | 🧹 Purge local temporary media cache files |
| `/help` | ❓ Display comprehensive categorized command and feature guide |

### 🧩 Native Antigravity Workflow & Reasoning Commands
| Command | Description |
|---|---|
| `/learn [topic]` | 🎓 Run Antigravity `<LEARN>` protocol to analyze recent turns and extract Policy/User/Memory rules |
| `/skills [name]` | 🧩 Scan workspace and global Agent Skills (`SKILL.md` frontmatter); browse list or view details |
| `/plan <requirement>` | 📋 Generate an Implementation Plan artifact analyzing state, steps, and verification before modifying code |
| `/grill-me <requirement>` (alias `/grill`) | 🥩 Architecture Interviewer mode, asking 3-5 critical edge-case questions before implementation |
| `/goal <target>` | 🎯 Autonomous goal-driven execution loop that self-debugs until the target is 100% completed |
| `/boost <task>` | 🚀 Enable deep thinking loop tailored for race conditions, subtle bugs, and complex algorithms |
| `/teamwork <task>` | 👥 Dispatch a collaborative multi-agent squad for repository-wide refactoring and long tasks |
| `/btw <question>` | 💡 Side-channel question asked in the background without blocking the primary task |
| `/browser <url/task>` | 🌐 Dispatch a sandboxed browser agent for live web data scraping, UI inspection, or verification |
| `/diff` | 📝 Instantly view uncommitted Git workspace diffs and statistics (`git diff`) |
| `/schedule <time> <cmd>` | ⏰ Schedule a one-shot countdown timer (e.g. `10m`, `1h`) or background recurring task |


---

## 🧬 Policy Injection

At the start of every new conversation, every rule in `MEMORY_DIR/policies/`
with `status: active` is injected into the prompt under a
`🚨 HARDLINE BEHAVIOR POLICIES` heading. Rules are **hand-written JSON files**.

- `status: active` is injected, anything else is not. Deleting a rule means
  removing its file.
- `policy_store.set_policy_status(rule_id, "active" | "disabled")` is the only
  switch. Nothing ages automatically.
- Injection writes only `last_injected_at`, purely observational:
  **injection is not usage.** The system knows a rule entered the prompt, not
  that it applied to the task, and not that it changed the output.
- A rule that fails to load logs `POLICY NOT LOADED`; losing all of them logs
  `HARDLINE POLICIES NOT INJECTED`. A constraint that vanishes without a word is
  exactly what this module exists to prevent.

### The automatic pipeline that used to be here

An LLM evaluator → evidence gate → proposal queue → human approval → rule
compiler pipeline lived in `evolution/`. It produced **zero rules** across its
entire lifetime: the evaluator needed an auxiliary API key that was never set,
so no candidate was ever generated. Meanwhile its queue accumulated one
unconsumed job per turn, and its polling was the source of a file descriptor
leak that took the bot off the air for hours.

The package has been removed. Every rule now in force was written by a person.

```bash
venv/bin/python3 -m test_policy_store      # injection, structured fields, manual control, loud failure
venv/bin/python3 -m test_command_menu      # command menu / handler consistency
venv/bin/python3 -m test_stream_limit      # NDJSON stream limit, watchdog restart contract
```

---

## 🕳️ Pitfalls

All measured on 2026-09-12, not inferred. Each entry carries the real symptom
and a searchable error string — what these share is that **failing looks like
working**.

### 1. The bot stops replying while the logs stay green

**Symptom**: `getUpdates` returns `200 OK` continuously, the process is alive,
the watchdog passes every minute — and not one reply goes out. Four hours
unnoticed.

**Cause**: file descriptor exhaustion. `launchctl limit maxfiles` has a soft
limit of **256** on macOS and every launchd service inherits it (a shell's
`ulimit -n` is 1048576, so running by hand works fine). Past the limit
`socket()` fails, but an established keep-alive connection needs no new fd, so
polling keeps succeeding.

The symptom never says "too many open files". It says:
- `sqlite3.connect()` → `unable to open database file` (the file exists, the directory is writable)
- `socket()` / `getaddrinfo()` → `[Errno 8] nodename nor servname provided, or not known` (looks like DNS; is not)

**Diagnosis**: `lsof -p <pid> | awk '$5=="REG"{print $9}' | sort | uniq -c | sort -rn` — the same file opened dozens of times is the leak.

**Hardening**: add `SoftResourceLimits` → `NumberOfFiles` = 8192 to the plist.

### 2. `with sqlite3.connect(path) as conn:` does not close the connection

Python's sqlite3 context manager **only manages the transaction**. It commits
or rolls back; it never closes. A 3-second poll loop leaked 2 fds every 3
seconds. Wrap it yourself with `finally: conn.close()`. This was the direct
cause of the item above.

### 3. `/compact` returned raw NDJSON as its "summary"

**Cause**: `asyncio.StreamReader.readline()` defaults to a **64 KiB** per-line
limit. agy emits one JSON object per line, and a long turn (1.26M tokens here)
exceeds that easily. `readline()` then raises
`ValueError: Separator is found, but chunk is longer than limit`; if that is
swallowed by `except: break`, the stream is abandoned, the terminating `result`
event never arrives, and a fallback running `json.loads()` over the whole NDJSON
buffer (which cannot parse more than one line) echoes the raw event stream as
the response.

**Fix**: `create_subprocess_exec(..., limit=32*1024*1024)`, and **do not swallow
readline errors**.

The same root cause reports `input_tokens: 0`, because usage lives in the
`result` event.

### 4. A bare `hi` costing 19,333 tokens

Layer-by-layer measurement (Gemini 3.8 Flash (High)):

| Condition | input tokens |
|---|---|
| Empty directory, no `--add-dir` | 13,048 |
| 409 dummy directories, no `--add-dir` | 13,050 |
| `cd ~` but no `--add-dir` | 13,065 |
| `--add-dir ~` | 19,333 |

**`--add-dir` is the only trigger**: it loads that directory's `AGENTS.md`
(+1,477) and every SKILL.md description under `.agents/skills/` (+4,808 — 70
skills at ~69 tokens each), re-sent on every tool round. **cwd does not trigger
it**, and omitting the flag costs no file access — the agent still reads and
writes via cwd.

agy does **not** inject a directory listing: 409 directories cost the same as an
empty one, so the price is not about workspace size. `--disable-slash-commands`
does nothing (19,339); it only disables slash expansion.

### 5. `cache_read_tokens: 0` does not mean caching is off

A single-turn test always shows 0, which is easy to misread. In a multi-round
task it engages from round 3 (measured: 16,286 / 16,283 / 16,278 / 20,341).
**Concluding from single-turn data gives you the opposite answer.**

### 6. The watchdog reported a successful restart; the bot never came back

`launchctl kickstart` exiting 0 means the command was accepted, not that the
process started. If the restart function reports nothing and the caller starts
its cooldown unconditionally, a failed restart is recorded as a success and
suppresses retries. **Success must be defined as the process actually being
back**, confirmed by polling.

### 7. `pkill -f "python.*bot\.py"` kills other bots

This machine also has `~/projects/drawbot/bot.py`. Stop scripts must filter by
**cwd**:

```bash
for PID in $(pgrep -f "[Pp]ython.*bot\.py"); do
    CWD="$(lsof -a -p "$PID" -d cwd -Fn | grep '^n' | cut -c2-)"
    [ "$CWD" = "$DIR" ] && kill "$PID"
done
```

Liveness detection needs the same scoping: too broad, and **a dead bot looks
alive** and is never restarted.

### 8. Injection is not usage

`injected != matched != affected_output`. Writing "the rule entered the prompt"
into `last_used_at` keeps the idle timer permanently reset, so automatic ageing
never fires — and anything depending on it (such as a pin that exempts a rule
from ageing) becomes decoration. **Check that the event you measure is the same
event as the semantics you want.**

### 9. When to swallow an exception

This project had 44 silent `except: pass / break`. Reviewing each, only 5 were
wrong. The line:

> **After this exception is swallowed, has something disappeared without anyone
> knowing?**

- Yes → it must speak (a rule not loaded, a state binding lost, a restart that
  did not happen)
- No → stay quiet (a failed Telegram `edit_text`, killing an already-dead
  process, skipping a non-JSON line)

Turning best-effort UI updates into errors only manufactures noise, and **noise
is another kind of silence** — the real ERROR drowns in it.

### 10. Verifying a step is not verifying the result

Committed twice during this debugging session: confirming "protocol.md loaded,
357 tokens" and treating the rule as in force (the user had an existing
conversation, so the `if not conv_id` injection condition never held and the
rule never reached the model); and confirming "the command exited 0" and
treating the restart as done.

**A successful edit is not evidence of correct behaviour.** Verification has to
land on the final observable behaviour — here, reading agy's own
`brain/<conv_id>/.system_generated/logs/transcript_full.jsonl` to confirm the
rule actually entered the prompt.

### 11. macOS Full Disk Access silently rejects binaries & repeatedly prompts for Python permissions

**Symptoms**: The user clicked "Allow" on permission popups, but the agent still triggered modal alerts (`Python 3.14 would like to access...`) on subsequent tasks (especially file searches or Python operations). Dragging `/opt/homebrew/bin/python3` or `python3.14` directly into macOS System Settings' Full Disk Access pane was **silently rejected with no entry added**.

**Root Cause**:
1. **Clicking popup "Allow" only grants single-folder access**: Popups add entries to "Files and Folders" (e.g. Desktop only). When the agent runs `find ~` and traverses into Photos, Calendars, Downloads, or Library, macOS fires **a brand new modal prompt for each independent privacy domain**.
2. **macOS System Settings drag-and-drop only accepts `.app` bundles**: Homebrew's `bin/python3.14` is a bare Unix Mach-O executable. The GUI silently discards it. The true host bundle is **`Python.app`** (the actual running process is hosted by `.../Resources/Python.app/Contents/MacOS/Python`).
3. **Broad home directory scans**: Running `find /Users/<user>` traverses into `~/Library` (Contacts, Mail, Messages), directly colliding with distinct TCC security boundaries.

**Fix**:
1. Add the real **`Python.app`** bundle into macOS **Full Disk Access**.
2. Restrict agent search scope in `protocol.md` to prevent unbounded `find ~` scans, constraining searches to `~/projects/`.

### 12. Multi-Step Agent Reasoning: Raw Concatenation Pollution

**Symptoms**: The displayed thought process contained repeating introductory paragraphs ("Understanding user request..." repeated 3–4 times), polluted by internal bookkeeping notes (`task state needs updating`, `task_state.md`).

**Root Cause**: In multi-step tool-execution turns, the LLM emits a micro-CoT before each tool call to self-align and prevent drift. Blindly joining raw chunks with `\n\n.join(chunks)` dumps the internal ReAct loop mechanics directly into the user's reading flow.

**Fix**: Sentence-level boilerplate stripping (`_clean_sentence_noise`) and 3-section structured synthesis ([Requirements & Planning] + [Key Findings & Discoveries] + [Conclusions & Next Actions]), displayed once in the status card without redundant double-printing.

### 13. Mid-Task Self-Kill Restart Severing Active Connections

**Symptoms**: When instructing the agent to modify bot code (e.g. `bot.py`), execution abruptly froze with no reply in Telegram. When asking "Why did it stop?", the LLM hallucinated that "the service reload triggered a tool timeout protection".

**Root Cause**: The agent proactively executed `restart.sh`, `launchctl kickstart`, or `pkill -f bot.py` mid-task to apply changes. Since the active `agy` subprocess was spawned by the parent bot process, the parent receiving a SIGTERM instantly destroyed all child processes and severed streaming IPC pipes without returning output.

**Fix**:
1. Explicitly forbid mid-task self restarts in `protocol.md`.
2. Add `is_agent_active()` check in `watchdog.py` to suppress restarts during active tasks.
3. Track active tasks in `bot.py` via an atomic state file; upon startup after unexpected restarts, proactively send an interruption alert card to Telegram so the user is never left hanging.

### 14. Agent "Async Hallucination": Promising Future Completion While Terminating the CLI

**Symptoms**: The agent confidently reported "I will proceed with testing in the background..." or "I will run step 2 later...", but then nothing ever happened and the task was abandoned.

**Root Cause**: The Telegram Bot invokes the agent in CLI single-turn mode (`agy --print`). When the model emits text containing future-tense promises without issuing another tool call, the CLI determines the turn is complete and exits (Exit 0). There is no daemon or persistent timer behind the scenes to resume execution.

**Fix**: Inject an ironclad Autonomous Completion Invariant into `protocol.md` and `agent_runner.py` turn prompts: strictly forbid future-tense promises and mandate continuous tool execution within the active turn until 100% verified.

### 15. Auto-Compaction Summary Injection False-Triggering Auto-Learning & Polluting Memory

**Symptoms**: After a >1M token session triggered pre-turn auto-compaction, a user sending a simple `hi` caused the background `/learn` reviewer to inspect the entire `【前續會話自動壓縮記憶注入】` wrapper as if it were a user correction, writing summary constraint lines into `USER.md` and bloating `user_transcripts`.

**Root Cause**: `run_agent_turn()` wrapped the summary into `current_prompt` before invoking `_run_agy_turn()` / `run_opencode_turn()`, which then passed the wrapped `prompt` instead of `original_prompt` to `auto_learn_from_turn()`, `monitor_and_extract()`, and `append_transcript()`.

**Fix**: Added an explicit `raw_user_prompt` parameter to `_run_agy_turn()` and `run_opencode_turn()` populated with `original_prompt`, strictly isolating system-injected handoff wrappers from background learning, memory extraction, and rolling transcripts.

---

## 🍏 macOS Permission Setup Guide (Unattended 24/7 Execution)

When running the Telegram Bot as a background daemon on macOS, agent operations involving file searches, code analysis, or Python automation will be intercepted by macOS TCC privacy prompts. If unattended, unresolved modal prompts cause tasks to stall or time out.

> [!IMPORTANT]
> **Key Traps**:
> 1. **Do not rely on folder popups**: Clicking "Allow" only authorizes that specific folder. Once the agent searches near Photos, Downloads, or Calendars, macOS prompts again.
> 2. **Do not drag the CLI binary `python3.14`**: System Settings silently rejects bare Mach-O executables. You must add the application bundle **`Python.app`**.

### Permanent Setup Steps:

#### Step 1: Grant Full Disk Access (FDA) [Crucial]
Run these two commands in your Mac terminal:
```bash
# 1. Open the Full Disk Access settings pane directly
open "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"

# 2. Highlight Python.app in Finder
open -R /opt/homebrew/Cellar/python@3.14/3.14.3_1/Frameworks/Python.framework/Versions/3.14/Resources/Python.app
```
* **Action**: Drag the highlighted **`Python.app`** (blue/yellow Python icon) from the Finder window into the Full Disk Access list, and ensure the toggle is switched **ON (blue)**.
* *(Alternatively, click the `+` icon at the bottom of the list, press `Cmd + Shift + G`, paste the path above, and click Open)*.

#### Step 2: Enable Accessibility & Developer Tools (Optional)
If executing window automation, mouse/keyboard simulation, or debugging:
* System Settings -> Privacy & Security -> **Accessibility**: Add and enable `Python.app` and `Terminal`.
* System Settings -> Privacy & Security -> **Developer Tools**: Enable `Terminal` and `Python`.

#### Step 3: Passwordless Sudo (Optional for root maintenance)
If allowing the bot to execute administrative commands without interactive password prompts:
```bash
echo "$USER ALL=(ALL) NOPASSWD: ALL" | sudo tee /etc/sudoers.d/antigravity-nopasswd
```

Once configured, run `./restart.sh` to reload the daemon with full disk access active.

---

## 🔄 Background Daemon Deployment

### Option A: tmux (Recommended)

```bash
tmux new -s agy-bot
cd ~/tg-antigravity-bot
source venv/bin/activate
python bot.py

# Detach: Press Ctrl + B, then D
# Re-attach: tmux attach -t agy-bot
```

### Option B: nohup

```bash
nohup python bot.py > bot.log 2>&1 &
```

### Option C: macOS Launchd Service (Auto-start on boot)

Create `~/Library/LaunchAgents/com.antigravity.tgbot.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.antigravity.tgbot</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/my/tg-antigravity-bot/venv/bin/python</string>
        <string>/Users/my/tg-antigravity-bot/bot.py</string>
    </array>
    <key>WorkingDirectory</key>
    <string>/Users/my/tg-antigravity-bot</string>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/Users/my/tg-antigravity-bot/bot_stdout.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/my/tg-antigravity-bot/bot_stderr.log</string>
</dict>
</plist>
```

Load service:
```bash
launchctl load ~/Library/LaunchAgents/com.antigravity.tgbot.plist
```

---

## 📄 License

[MIT](LICENSE) © 2026 whypuss
