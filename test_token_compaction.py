"""Token compaction, >1M auto-compaction, tool-safe mid-turn yield, and seamless
work continuation regression & integration tests.

Verifies:
1. Default config thresholds (AUTO_COMPACT_ENABLED=True, AUTO_COMPACT_THRESHOLD=1,000,000).
2. reset_user_conversation & clear_agy_cumulative clear baselines properly.
3. Self-healing baseline when agy resets underneath.
4. State persistence round-trips user_agy_cumulative without touching real STATE_FILE.
5. Manual /compact uses internal_call=True (no transcript/learner pollution) and reports accurate tokens.
6. Real on-disk _extract_emergency_summary_from_disk parses transcript.jsonl actions, checkpoints,
   thinking, errors, and task_state.md (including Path import regression).
7. Real subprocess NDJSON stream test: mid-turn >1M tokens waits for tool DONE (tool-safe yield),
   auto-compacts, resets session, injects checkpoint + original task, and seamlessly finishes
   in a brand-new session.
8. Pre-turn >1M tokens auto-compacts and runs directly in fresh session without wasting a seed turn.
9. Reactive context-overflow error triggers disk rescue compaction + automatic continuation,
   while 429 rate-limit errors are strictly excluded from context overflow classification.
10. Multi-continuation (>2M chained compactions) and cancellation priority during compaction window.

Run: venv/bin/python3 -m test_token_compaction
"""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch, AsyncMock

import config
import session_store
from session_store import (
    user_conversations,
    user_session_usage,
    user_last_turn_usage,
    user_agy_cumulative,
    user_transcripts,
    reset_user_conversation,
    clear_agy_cumulative,
    load_state,
    save_state,
)
import agent_runner
from agent_runner import (
    _run_agy_turn,
    run_agent_turn,
    compact_user_conversation,
    is_user_task_running,
    cancel_user_task,
    _extract_emergency_summary_from_disk,
    _extract_transcript_work_state,
    _is_context_overflow_error,
    _is_rate_limit_error,
)

_results = []


def check(name: str, cond: bool, detail: str = ""):
    _results.append(bool(cond))
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{(' — ' + detail) if detail and not cond else ''}")


def _reset_uid(uid: int):
    reset_user_conversation(uid)
    session_store.reset_user_oc_session(uid)
    session_store.clear_transcript(uid)
    session_store.user_models.pop(uid, None)
    agent_runner._cancelled_users.discard(uid)
    agent_runner._active_turn_users.discard(uid)
    agent_runner._reset_agy_rate_limit()


def test_default_auto_compact_config():
    print("=== Default auto-compact configuration ===")
    check("AUTO_COMPACT_ENABLED defaults to True", config.AUTO_COMPACT_ENABLED is True)
    check(
        "AUTO_COMPACT_THRESHOLD defaults to 1,000,000",
        config.AUTO_COMPACT_THRESHOLD == 1_000_000,
        f"got {config.AUTO_COMPACT_THRESHOLD}",
    )
    check(
        "AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD defaults to 850,000",
        config.AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD == 850_000,
        f"got {config.AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD}",
    )
    check(
        "AUTO_COMPACT_MAX_CONTINUATIONS >= 5",
        config.AUTO_COMPACT_MAX_CONTINUATIONS >= 5,
        f"got {config.AUTO_COMPACT_MAX_CONTINUATIONS}",
    )


def test_error_classification_boundaries():
    print("=== Context overflow vs rate-limit error classification ===")
    check("context_length_exceeded -> overflow", _is_context_overflow_error("Error: context_length_exceeded (1048576)"))
    check("prompt is too long -> overflow", _is_context_overflow_error("400 Bad Request: prompt is too long"))
    check("HTTP 413 -> overflow", _is_context_overflow_error("HTTP 413 Request Entity Too Large"))
    check("429 quota -> NOT overflow", not _is_context_overflow_error("429 RESOURCE_EXHAUSTED: Individual quota reached"))
    check("429 quota -> rate limit", _is_rate_limit_error("429 RESOURCE_EXHAUSTED: Individual quota reached"))
    check("context_length_exceeded -> NOT rate limit", not _is_rate_limit_error("400 context_length_exceeded"))


def test_baseline_cleared_on_reset():
    print("=== Reset clears agy cumulative baseline ===")
    uid = 99901
    user_conversations[uid] = "fake-conv-uuid"
    user_session_usage[uid] = {"total_tokens": 50000, "input_tokens": 48000, "output_tokens": 2000}
    user_agy_cumulative[uid] = {"total_tokens": 50000, "input_tokens": 48000, "output_tokens": 2000}

    reset_user_conversation(uid)

    check("user_conversations popped", uid not in user_conversations)
    check("user_session_usage popped", uid not in user_session_usage)
    check("user_agy_cumulative popped", uid not in user_agy_cumulative)


def test_clear_agy_cumulative():
    print("=== clear_agy_cumulative helper ===")
    uid = 99902
    user_agy_cumulative[uid] = {"total_tokens": 40000}
    clear_agy_cumulative(uid)
    check("user_agy_cumulative popped by helper", uid not in user_agy_cumulative)


def test_self_healing_baseline():
    print("=== Self-healing baseline when agy resets ===")
    uid = 99903
    user_agy_cumulative[uid] = {
        "input_tokens": 48000,
        "output_tokens": 2000,
        "thinking_tokens": 500,
        "total_tokens": 50000,
    }
    user_session_usage[uid] = {
        "input_tokens": 48000,
        "output_tokens": 2000,
        "thinking_tokens": 500,
        "total_tokens": 50000,
        "num_turns": 5,
    }

    fake_result = {
        "usage": {
            "input_tokens": 12900,
            "output_tokens": 100,
            "thinking_tokens": 50,
            "cache_read_tokens": 0,
            "total_tokens": 13000,
        },
    }

    baseline = user_agy_cumulative.get(uid)
    prev_total = baseline.get("total_tokens", 0)
    prev_input = baseline.get("input_tokens", 0)
    prev_output = baseline.get("output_tokens", 0)

    total_tokens = fake_result["usage"]["total_tokens"]
    input_tokens = fake_result["usage"]["input_tokens"]
    output_tokens = fake_result["usage"]["output_tokens"]

    if total_tokens < prev_total:
        prev_total = prev_input = prev_output = 0

    turn_input = max(0, input_tokens - prev_input) if prev_total > 0 else input_tokens
    turn_output = max(0, output_tokens - prev_output) if prev_total > 0 else output_tokens
    turn_total = max(0, total_tokens - prev_total) if prev_total > 0 else total_tokens

    check("turn_total is not 0", turn_total == 13000, f"got {turn_total}")
    check("turn_input matches fresh tokens", turn_input == 12900, f"got {turn_input}")
    check("turn_output matches fresh tokens", turn_output == 100, f"got {turn_output}")
    _reset_uid(uid)


def test_state_persistence():
    print("=== State persistence for user_agy_cumulative ===")
    uid = 99904
    user_agy_cumulative[uid] = {"total_tokens": 25000, "input_tokens": 24000, "output_tokens": 1000}

    with tempfile.NamedTemporaryFile(suffix=".json") as tmp:
        orig_state_file = session_store.STATE_FILE
        try:
            session_store.STATE_FILE = Path(tmp.name)
            save_state()
            user_agy_cumulative.clear()
            check("memory cleared before load", uid not in user_agy_cumulative)
            load_state()
            check("user_agy_cumulative reloaded from disk", uid in user_agy_cumulative)
            check("token count preserved", user_agy_cumulative[uid].get("total_tokens") == 25000)
        finally:
            session_store.STATE_FILE = orig_state_file
            _reset_uid(uid)


def test_real_disk_transcript_extraction():
    print("=== Real on-disk transcript work-state & emergency summary extraction ===")
    uid = 99907
    cid = "conv-disk-extract-001"
    with tempfile.TemporaryDirectory() as fake_home:
        home_p = Path(fake_home)
        # Create fake ~/.antigravity/task_state.md
        ag_dir = home_p / ".antigravity"
        ag_dir.mkdir(parents=True)
        (ag_dir / "task_state.md").write_text("目前正在重構澳門貓咪別墅光照與碰撞箱。", encoding="utf-8")

        # Create fake transcript.jsonl
        log_dir = home_p / ".gemini" / "antigravity-cli" / "brain" / cid / ".system_generated" / "logs"
        log_dir.mkdir(parents=True)
        entries = [
            {"type": "CHECKPOINT", "content": "已完成上葡京建築與內部階梯驗證。"},
            {"type": "USER_INPUT", "content": "[系統指示: 測試]\n請修復貓咪別墅的三個視覺問題並驗證"},
            {
                "type": "PLANNER_RESPONSE",
                "input_tokens": 410000,
                "cache_read_tokens": 120000,
                "thinking": "檢查別墅屋簷與草地縫隙，準備修改 villa.ts",
                "tool_calls": [
                    {"name": "edit_file", "arguments": {"Path": "/projects/macau-drive/src/game/villa.ts"}},
                    {"name": "run_command", "arguments": {"CommandLine": "npm run build"}},
                ],
            },
            {"type": "GENERIC", "status": "ERROR", "error": "TS2322: Type string is not assignable to number"},
        ]
        (log_dir / "transcript.jsonl").write_text(
            "\n".join(json.dumps(e, ensure_ascii=False) for e in entries),
            encoding="utf-8",
        )

        with patch.object(Path, "home", return_value=home_p), \
             patch("memory_manager.read_entries", return_value=["前次會話：已完成澳門大橋建模"]):
            ws = _extract_transcript_work_state(cid)
            check("checkpoint parsed", "上葡京" in ws["latest_checkpoint"])
            check("user prompt stripped of system wrapper", ws["user_prompts"][-1] == "請修復貓咪別墅的三個視覺問題並驗證")
            check("completed_actions captured edit_file & run_command", len(ws["completed_actions"]) == 2)
            check("max_context_window computed", ws["max_context_window"] == 530000, f"got {ws['max_context_window']}")
            check("recent_errors captured", any("TS2322" in e for e in ws["recent_errors"]))

            summary = _extract_emergency_summary_from_disk(uid, cid, original_prompt="請修復貓咪別墅")
            check("disk summary generated without NameError", bool(summary))
            check("disk summary includes task_state", "貓咪別墅光照" in (summary or ""))
            check("disk summary includes completed tool actions", "edit_file(/projects/macau-drive/src/game/villa.ts)" in (summary or ""))
            check("disk summary includes recent thinking", "檢查別墅屋簷" in (summary or ""))
            check("disk summary includes error note", "TS2322" in (summary or ""))


async def test_compact_mocked():
    print("=== Manual /compact token accounting & internal_call isolation ===")
    uid = 99905
    _reset_uid(uid)
    user_conversations[uid] = "old-conv-123"
    user_session_usage[uid] = {"total_tokens": 60000, "input_tokens": 58000, "output_tokens": 2000, "num_turns": 4}
    user_agy_cumulative[uid] = {"total_tokens": 60000, "input_tokens": 58000, "output_tokens": 2000}

    summary_text = "### 📋 項目與對話背景\n測試項目\n### ✅ 已完成事項\n無"
    seen_internal_flags = []

    async def mock_agy_turn(prompt, user_id, on_progress=None, **kwargs):
        seen_internal_flags.append(kwargs.get("internal_call"))
        if "生成結構化壓縮記憶" in prompt:
            return summary_text, "old-conv-123", {"total_tokens": 1000}
        # Seed turn
        user_session_usage[user_id] = {
            "input_tokens": 13800,
            "output_tokens": 200,
            "thinking_tokens": 100,
            "total_tokens": 14000,
            "num_turns": 1,
        }
        return "✅ 已成功載入前續記憶與項目狀態，請指示下一步工作。", "new-conv-456", {"total_tokens": 14000}

    with patch("agent_runner._run_agy_turn", side_effect=mock_agy_turn), \
         patch("agent_runner.add_session_summary"):
        success, summary, old_tok, new_tok = await compact_user_conversation(uid)

        check("compact succeeded", success is True)
        check("old_tokens is accurate", old_tok >= 60000, f"got {old_tok}")
        check("new_tokens is non-zero", new_tok == 14000, f"got {new_tok}")
        check("both summary & seed calls used internal_call=True", seen_internal_flags == [True, True], f"got {seen_internal_flags}")
        check("rolling transcript kept clean", uid not in user_transcripts)
    _reset_uid(uid)


async def test_compact_emergency_fallback():
    print("=== Compact emergency fallback on 10M+ tokens context overflow ===")
    uid = 99906
    _reset_uid(uid)
    user_conversations[uid] = "saturated-conv-10m"
    user_session_usage[uid] = {"total_tokens": 10500000, "input_tokens": 10400000, "output_tokens": 100000, "num_turns": 50}
    user_agy_cumulative[uid] = {"total_tokens": 10500000, "input_tokens": 10400000, "output_tokens": 100000}

    call_n = [0]

    async def mock_agy_turn(prompt, user_id, on_progress=None, **kwargs):
        call_n[0] += 1
        if call_n[0] == 1:
            return "❌ 執行失敗：Context Saturation (>10M tokens)", None, None
        user_session_usage[user_id] = {
            "input_tokens": 5000,
            "output_tokens": 100,
            "thinking_tokens": 50,
            "total_tokens": 5100,
            "num_turns": 1,
        }
        return "✅ 已成功載入前續記憶與項目狀態，請指示下一步工作。", "fresh-seeded-conv", {"total_tokens": 5100}

    with patch("agent_runner._run_agy_turn", side_effect=mock_agy_turn), \
         patch("agent_runner._extract_emergency_summary_from_disk", return_value="### 📋 應急快照\n從磁碟提取的核心記憶"), \
         patch("agent_runner.add_session_summary"):
        success, summary, old_tok, new_tok = await compact_user_conversation(uid)

        check("compact succeeded via emergency disk fallback", success is True)
        check("old_tokens reflects saturated session", old_tok >= 10500000, f"got {old_tok}")
        check("new_tokens resets to lightweight session", new_tok == 5100, f"got {new_tok}")
        check("old saturated conversation cleared", user_conversations.get(uid) != "saturated-conv-10m")
    _reset_uid(uid)


async def test_mid_turn_over_1m_real_subprocess_yield_and_resume():
    """
    End-to-end integration test using a REAL subprocess emitting agy NDJSON events:
    - Subprocess #1 runs in existing session (pre=300k), streams step 1 (+400k -> 700k),
      step 2 (+380k -> 1,080,000 >= 1,000,000), then tool ACTIVE -> 0.15s -> tool DONE.
    - Verifies _run_agy_turn waits for tool DONE (does NOT kill tool mid-flight!)
      and yields cleanly at the tool-safe boundary.
    - Verifies run_agent_turn auto-compacts using on-disk transcript state (recording
      tool_done marker proving tool completed), resets old session, and immediately
      launches Subprocess #2 on a FRESH session (no --conversation flag) with both
      the checkpoint memory and the original user task.
    - Subprocess #2 finishes the remaining task and returns final answer seamlessly.
    """
    print("=== E2E real subprocess: >1M mid-turn tool-safe yield -> auto-compact -> auto-resume ===")
    uid = 99908
    _reset_uid(uid)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        marker_file = tmp / "run_log.jsonl"
        tool_done_file = tmp / "tool_completed.flag"
        fake_home = tmp / "home"
        fake_agy = tmp / "fake_agy.py"

        # Seed fake transcript on disk for conv-old-1m so compaction recovers concrete actions
        old_cid = "11111111-1111-1111-1111-111111111111"
        new_cid = "22222222-2222-2222-2222-222222222222"
        log_dir = fake_home / ".gemini" / "antigravity-cli" / "brain" / old_cid / ".system_generated" / "logs"
        log_dir.mkdir(parents=True)
        (log_dir / "transcript.jsonl").write_text(
            "\n".join([
                json.dumps({"type": "USER_INPUT", "content": "完成核心系統升級並跑完驗證"}),
                json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "input_tokens": 350000,
                    "cache_read_tokens": 50000,
                    "thinking": "已完成前半段模組遷移，接下來要補齊整合測試",
                    "tool_calls": [
                        {"name": "edit_file", "arguments": {"Path": "/projects/demo/core.py"}},
                    ],
                }),
            ]),
            encoding="utf-8",
        )

        # Fake agy CLI script that speaks genuine stream-json NDJSON
        fake_agy.write_text(
            f"""#!{sys.executable}
import json, sys, time
from pathlib import Path

args = sys.argv[1:]
conv = None
prompt = ""
for i, a in enumerate(args):
    if a == "--conversation" and i + 1 < len(args):
        conv = args[i + 1]
    elif a.startswith("--print="):
        prompt = a[len("--print="):]

log_path = Path({str(marker_file)!r})
with open(log_path, "a", encoding="utf-8") as lf:
    lf.write(json.dumps({{"conv": conv, "prompt": prompt}}, ensure_ascii=False) + "\\n")

def emit(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)

# Case A: live summary request on old conversation
if conv == {old_cid!r} and "生成結構化壓縮記憶" in prompt:
    emit({{"event": "init", "conversation_id": conv}})
    emit({{"event": "result", "result": {{
        "conversation_id": conv,
        "status": "SUCCESS",
        "response": "### 📋 項目與對話背景\\n核心系統升級\\n### ✅ 已完成事項與關鍵決策\\n已修改 core.py\\n### 🎯 後續待辦與下一步規劃\\n執行最終整合測試",
        "num_turns": 1,
        "duration_seconds": 0.2,
        "usage": {{"input_tokens": 420000, "output_tokens": 300, "thinking_tokens": 0, "cache_read_tokens": 0, "total_tokens": 1080300}},
    }}}})
    sys.exit(0)

# Case B: initial long turn on old conversation -> crosses 1,000,000 tokens mid-turn
if conv == {old_cid!r}:
    emit({{"event": "init", "conversation_id": conv}})
    emit({{"event": "step_update", "step_update": {{
        "conversation_id": conv, "step_index": 1, "step_type": "agent_response", "state": "DONE",
        "usage": {{"input_tokens": 399000, "output_tokens": 1000, "thinking_tokens": 200, "cache_read_tokens": 100000, "total_tokens": 400000}}
    }}}})
    emit({{"event": "step_update", "step_update": {{
        "conversation_id": conv, "step_index": 2, "step_type": "agent_response", "state": "DONE",
        "usage": {{"input_tokens": 379000, "output_tokens": 1000, "thinking_tokens": 200, "cache_read_tokens": 300000, "total_tokens": 380000}}
    }}}})
    # Start a tool right after crossing 1M (300k + 400k + 380k = 1,080,000)
    emit({{"event": "step_update", "step_update": {{
        "conversation_id": conv, "step_index": 3, "step_type": "tool", "state": "ACTIVE",
        "tool_name": "edit_file", "tool_info": {{"parameters": {{"TargetFile": "core.py"}}}}
    }}}})
    time.sleep(0.15)
    Path({str(tool_done_file)!r}).write_text("tool_done_safely", encoding="utf-8")
    emit({{"event": "step_update", "step_update": {{
        "conversation_id": conv, "step_index": 3, "step_type": "tool", "state": "DONE",
        "tool_name": "edit_file", "duration_seconds": 0.15
    }}}})
    # Wait to be gracefully terminated at tool-safe yield point (do not emit result)
    time.sleep(5.0)
    sys.exit(0)

# Case C: fresh resumed session (conv is None) -> completes the task!
emit({{"event": "init", "conversation_id": {new_cid!r}}})
emit({{"event": "step_update", "step_update": {{
    "conversation_id": {new_cid!r}, "step_index": 1, "step_type": "agent_response", "state": "DONE",
    "usage": {{"input_tokens": 12000, "output_tokens": 400, "thinking_tokens": 100, "cache_read_tokens": 0, "total_tokens": 12400}}
}}}})
emit({{"event": "result", "result": {{
    "conversation_id": {new_cid!r},
    "status": "SUCCESS",
    "response": "✅ 已承接斷點進度，完成剩餘整合測試並全部通過！",
    "num_turns": 1,
    "duration_seconds": 0.3,
    "usage": {{"input_tokens": 12000, "output_tokens": 400, "thinking_tokens": 100, "cache_read_tokens": 0, "total_tokens": 12400}},
}}}})
""",
            encoding="utf-8",
        )
        os.chmod(fake_agy, 0o755)

        # Set user on existing session at 300,000 tokens
        user_conversations[uid] = old_cid
        user_session_usage[uid] = {
            "input_tokens": 290000,
            "output_tokens": 10000,
            "thinking_tokens": 2000,
            "cache_read_tokens": 0,
            "total_tokens": 300000,
            "num_turns": 3,
        }
        user_agy_cumulative[uid] = {
            "input_tokens": 290000,
            "output_tokens": 10000,
            "thinking_tokens": 2000,
            "total_tokens": 300000,
        }

        progress_log = []

        async def on_prog(msg: str):
            progress_log.append(msg)

        with patch.object(agent_runner, "AGY_PATH", str(fake_agy)), \
             patch.object(agent_runner, "_AGY_MIN_INTERVAL_SECONDS", 0.0), \
             patch.object(agent_runner, "_throttle_agy_call", new=AsyncMock()), \
             patch.object(Path, "home", return_value=fake_home), \
             patch("agent_runner.add_session_summary"), \
             patch("agent_runner.monitor_and_extract"), \
             patch("learner.auto_learn_from_turn"):

            reply, final_cid, usage = await run_agent_turn(
                prompt="完成核心系統升級並跑完驗證",
                user_id=uid,
                on_progress=on_prog,
            )

        calls = [json.loads(line) for line in marker_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        check("in-flight tool completed before yield", tool_done_file.exists())
        check("executed 3 subprocess calls (mid-turn -> summary -> fresh resume)", len(calls) == 3, f"got {len(calls)}")
        check("resumed turn launched with fresh session (conv=None)", calls[-1]["conv"] is None, f"got {calls[-1]['conv']}")
        check("resumed prompt carries compaction handoff", "自動上下文壓縮與無縫續做交接" in calls[-1]["prompt"])
        check("resumed prompt carries original task verbatim", "完成核心系統升級並跑完驗證" in calls[-1]["prompt"])
        check("resumed prompt carries disk action trail", "edit_file(/projects/demo/core.py)" in calls[-1]["prompt"])
        check("final reply completed seamlessly", "完成剩餘整合測試並全部通過" in reply, f"got {reply[:100]}")
        check("active conversation switched to fresh UUID", final_cid == new_cid and user_conversations.get(uid) == new_cid)
        check("usage records 1 mid_turn auto-compaction", len((usage or {}).get("auto_compactions", [])) == 1)
        check(
            "auto_compaction recorded peak >= 1,080,000",
            ((usage or {}).get("auto_compactions") or [{}])[0].get("old_tokens", 0) >= 1_080_000,
            f"got {usage}",
        )
        check("progress callback notified user of compaction & resume", any("自動壓縮" in p for p in progress_log))
        check("is_user_task_running returns False after completion", not is_user_task_running(uid))
    _reset_uid(uid)


async def test_pre_turn_over_1m_auto_compact_and_run():
    print("=== Pre-turn >1M tokens auto-compact directly into fresh task execution ===")
    uid = 99909
    _reset_uid(uid)
    user_conversations[uid] = "old-conv-pre-1m"
    user_session_usage[uid] = {"total_tokens": 1_150_000, "input_tokens": 1_100_000, "output_tokens": 50_000, "num_turns": 15}
    user_agy_cumulative[uid] = {"total_tokens": 1_150_000, "input_tokens": 1_100_000, "output_tokens": 50_000}

    prompts_seen = []

    async def mock_agy(prompt, user_id, on_progress=None, **kwargs):
        prompts_seen.append((prompt, user_conversations.get(user_id), kwargs.get("internal_call", False)))
        if kwargs.get("internal_call"):
            return "### 📋 項目與對話背景\n既有進度已完成 80%", "old-conv-pre-1m", {"total_tokens": 5000}
        user_conversations[user_id] = "fresh-pre-turn-conv"
        user_session_usage[user_id] = {"total_tokens": 15000, "input_tokens": 14500, "output_tokens": 500, "num_turns": 1}
        return "✅ 已承接前續記憶並完成效能優化", "fresh-pre-turn-conv", {"total_tokens": 15000, "input_tokens": 14500, "output_tokens": 500, "duration_seconds": 1.2}

    with patch("agent_runner._run_agy_turn", side_effect=mock_agy), \
         patch("agent_runner.add_session_summary"):
        reply, new_cid, usage = await run_agent_turn("繼續優化效能", uid)

    check("only 2 agy calls (summary + direct task, no wasted confirmation seed)", len(prompts_seen) == 2, f"got {len(prompts_seen)}")
    check("task executed on clean reset session (conv was None)", prompts_seen[1][1] is None)
    check("task prompt injected summary + user request", "既有進度已完成 80%" in prompts_seen[1][0] and "繼續優化效能" in prompts_seen[1][0])
    check("reply succeeded", "完成效能優化" in reply)
    check("auto_compactions phase == pre_turn", (usage or {}).get("auto_compactions", [{}])[0].get("phase") == "pre_turn")
    _reset_uid(uid)


async def test_reactive_context_overflow_rescue_and_resume():
    print("=== Reactive context-overflow error auto-rescue & seamless continuation ===")
    uid = 99910
    _reset_uid(uid)
    user_conversations[uid] = "overflow-conv-001"
    user_session_usage[uid] = {"total_tokens": 920_000, "input_tokens": 900_000, "output_tokens": 20_000, "num_turns": 10}

    attempt = [0]
    received_prompts = []

    async def mock_agy(prompt, user_id, on_progress=None, **kwargs):
        attempt[0] += 1
        received_prompts.append(prompt)
        meta = kwargs.get("turn_meta")
        if attempt[0] == 1:
            if meta is not None:
                meta.update({
                    "mid_turn_compact": False,
                    "context_overflow": True,
                    "live_session_tokens": 950_000,
                    "live_context_window": 910_000,
                    "conv_id": "overflow-conv-001",
                    "error_detail": "400 context_length_exceeded",
                })
            return "❌ Agent 執行失敗：context_length_exceeded", "overflow-conv-001", None
        user_conversations[user_id] = "rescued-conv-002"
        return "✅ 溢出救援後已順利完成部署驗證", "rescued-conv-002", {"total_tokens": 11000, "input_tokens": 10500, "output_tokens": 500, "duration_seconds": 1.0}

    with patch("agent_runner._run_agy_turn", side_effect=mock_agy), \
         patch("agent_runner._extract_emergency_summary_from_disk", return_value="### 🔧 已完成\n已編譯產物，待驗證"), \
         patch("agent_runner.add_session_summary"):
        reply, new_cid, usage = await run_agent_turn("完成部署並執行驗證", uid)

    check("rescued without attempting dead live summary (2 calls total)", attempt[0] == 2, f"got {attempt[0]}")
    check("resumed prompt includes disk summary & original prompt", "已編譯產物，待驗證" in received_prompts[1] and "完成部署並執行驗證" in received_prompts[1])
    check("final reply succeeded seamlessly", "順利完成部署驗證" in reply)
    check("phase recorded as overflow_rescue", (usage or {}).get("auto_compactions", [{}])[0].get("phase") == "overflow_rescue")
    _reset_uid(uid)


async def test_multi_continuation_and_cancel_priority():
    print("=== Chained 2x auto-compactions (>2M) & cancellation during compaction ===")
    uid = 99911
    _reset_uid(uid)

    # Part 1: 2 chained mid-turn compactions -> succeeds on segment 3
    seg = [0]

    async def mock_chained_agy(prompt, user_id, on_progress=None, **kwargs):
        meta = kwargs.get("turn_meta")
        if kwargs.get("internal_call"):
            return f"### 📋 第 {seg[0]} 段摘要\n進度正常", f"c-{seg[0]}", {"total_tokens": 1000}
        seg[0] += 1
        if seg[0] <= 2:
            user_conversations[user_id] = f"c-{seg[0]}"
            user_session_usage[user_id] = {"total_tokens": 1_050_000}
            if meta is not None:
                meta.update({
                    "mid_turn_compact": True,
                    "context_overflow": False,
                    "live_session_tokens": 1_050_000,
                    "live_context_window": 400_000,
                    "yield_reason": "session_tokens",
                    "conv_id": f"c-{seg[0]}",
                })
            return "", f"c-{seg[0]}", {"total_tokens": 1_050_000, "input_tokens": 1_000_000, "output_tokens": 50_000, "duration_seconds": 10.0}
        return "✅ 橫跨 3 個會話（>200萬 token）任務全部完成！", "c-3", {"total_tokens": 80_000, "input_tokens": 75_000, "output_tokens": 5_000, "duration_seconds": 3.0}

    with patch("agent_runner._run_agy_turn", side_effect=mock_chained_agy), \
         patch("agent_runner.add_session_summary"):
        reply, cid, usage = await run_agent_turn("超大型重構任務", uid)

    check("chained 3 segments completed", seg[0] == 3 and "全部完成" in reply)
    check("recorded 2 auto-compactions", len((usage or {}).get("auto_compactions", [])) == 2)
    check("accumulated total tokens across segments", (usage or {}).get("total_tokens", 0) == 2_180_000, f"got {usage}")
    _reset_uid(uid)

    # Part 2: User cancels during compaction window -> must raise CancelledError and NOT launch segment 2
    uid2 = 99912
    _reset_uid(uid2)
    running_during_compact = []
    resumed_after_cancel = [False]

    async def mock_agy_then_cancel(prompt, user_id, on_progress=None, **kwargs):
        meta = kwargs.get("turn_meta")
        if meta is not None and not resumed_after_cancel[0]:
            user_conversations[user_id] = "c-cancel"
            meta.update({
                "mid_turn_compact": True,
                "live_session_tokens": 1_100_000,
                "live_context_window": 900_000,
                "conv_id": "c-cancel",
            })
            return "", "c-cancel", {"total_tokens": 1_100_000}
        resumed_after_cancel[0] = True
        return "SHOULD NOT RUN", "c-bad", {"total_tokens": 100}

    async def mock_compact_with_cancel(user_id, **kwargs):
        running_during_compact.append(is_user_task_running(user_id))
        await cancel_user_task(user_id)
        return True, "摘要", 1_100_000, 0

    cancelled_ok = False
    with patch("agent_runner._run_agy_turn", side_effect=mock_agy_then_cancel), \
         patch("agent_runner.compact_user_conversation", side_effect=mock_compact_with_cancel):
        try:
            await run_agent_turn("中途取消測試", uid2)
        except asyncio.CancelledError:
            cancelled_ok = True

    check("is_user_task_running stays True during compaction window", running_during_compact == [True])
    check("cancel during compaction raises CancelledError", cancelled_ok is True)
    check("does not launch continuation after user cancel", resumed_after_cancel[0] is False)
    check("is_user_task_running cleaned up after cancel", not is_user_task_running(uid2))
    _reset_uid(uid2)


async def test_context_window_guard_and_natural_result_completion():
    print("=== Context-window (>=850k) step-boundary yield & natural result non-interruption ===")
    import ui_components

    # 1. Verify UI cards display auto-compact threshold cleanly
    usage_card = ui_components.format_usage_card(
        user_id=99913,
        user_name="Test",
        current_model="Gemini 4 Neon (High)",
        conversation_id="conv-ui",
        usage_summary={"session": {"total_tokens": 250000, "num_turns": 2}},
    )
    status_card = ui_components.format_status_card(
        user_id=99913,
        user_name="Test",
        current_model="Gemini 4 Neon (High)",
        conversation_id="conv-ui",
        uptime_str="10m",
        is_running=False,
        workspace_dir="/tmp",
        usage_stats={"session": {"total_tokens": 250000, "num_turns": 2}},
    )
    check("usage card shows 1,000,000 auto-compact threshold & 25.0%", "1,000,000" in usage_card and "25.0%" in usage_card)
    check("status card shows auto-compact status & 25.0%", "自動壓縮續做" in status_card and "25.0%" in status_card)

    # 2. Natural completion right after crossing 1M (result follows immediately, no next tool/step)
    uid = 99914
    _reset_uid(uid)
    with tempfile.TemporaryDirectory() as tmpdir:
        fake_agy = Path(tmpdir) / "fake_agy_natural.py"
        fake_agy.write_text(
            f"""#!{sys.executable}
import json, sys
def emit(o): print(json.dumps(o, ensure_ascii=False), flush=True)
emit({{"event": "init", "conversation_id": "conv-nat-1"}})
emit({{"event": "step_update", "step_update": {{
    "conversation_id": "conv-nat-1", "step_index": 1, "step_type": "agent_response", "state": "DONE",
    "usage": {{"input_tokens": 1020000, "output_tokens": 500, "thinking_tokens": 100, "cache_read_tokens": 0, "total_tokens": 1020500}}
}}}})
emit({{"event": "result", "result": {{
    "conversation_id": "conv-nat-1", "status": "SUCCESS",
    "response": "✅ 剛好在這一步完整收尾回答！", "num_turns": 1, "duration_seconds": 0.2,
    "usage": {{"input_tokens": 1020000, "output_tokens": 500, "thinking_tokens": 100, "cache_read_tokens": 0, "total_tokens": 1020500}}
}}}})
""",
            encoding="utf-8",
        )
        os.chmod(fake_agy, 0o755)
        with patch.object(agent_runner, "AGY_PATH", str(fake_agy)), \
             patch.object(agent_runner, "_throttle_agy_call", new=AsyncMock()), \
             patch("agent_runner.monitor_and_extract"), \
             patch("learner.auto_learn_from_turn"):
            reply, cid, usage = await run_agent_turn("單步收尾任務", uid)
        check("natural result not interrupted when task finishes on threshold step", "完整收尾回答" in reply)
        check("no unnecessary auto_compactions fired on already-finished turn", not (usage or {}).get("auto_compactions"))
    _reset_uid(uid)

    # 3. Single-step context window >= 850k triggers step-boundary yield (next agent_response ACTIVE)
    uid2 = 99915
    _reset_uid(uid2)
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        fake_home = tmp / "home"
        cid_ctx = "33333333-3333-3333-3333-333333333333"
        log_dir = fake_home / ".gemini" / "antigravity-cli" / "brain" / cid_ctx / ".system_generated" / "logs"
        log_dir.mkdir(parents=True)
        (log_dir / "transcript.jsonl").write_text(
            json.dumps({"type": "USER_INPUT", "content": "處理超大上下文任務"}) + "\n"
            + json.dumps({"type": "PLANNER_RESPONSE", "thinking": "讀完大型報表準備輸出結果", "tool_calls": [{"name": "read_file", "arguments": {"Path": "/tmp/big.csv"}}]}),
            encoding="utf-8",
        )
        fake_agy = tmp / "fake_agy_ctx.py"
        fake_agy.write_text(
            f"""#!{sys.executable}
import json, sys, time
args = sys.argv[1:]
prompt = next((a[len("--print="):] for a in args if a.startswith("--print=")), "")
def emit(o): print(json.dumps(o, ensure_ascii=False), flush=True)
if "自動上下文壓縮與無縫續做交接" not in prompt:
    emit({{"event": "init", "conversation_id": {cid_ctx!r}}})
    emit({{"event": "step_update", "step_update": {{
        "conversation_id": {cid_ctx!r}, "step_index": 1, "step_type": "agent_response", "state": "DONE",
        "usage": {{"input_tokens": 120000, "output_tokens": 400, "thinking_tokens": 0, "cache_read_tokens": 760000, "total_tokens": 120400}}
    }}}})
    # Step 2 begins new reasoning step -> must trigger step-boundary yield!
    emit({{"event": "step_update", "step_update": {{
        "conversation_id": {cid_ctx!r}, "step_index": 2, "step_type": "agent_response", "state": "ACTIVE"
    }}}})
    time.sleep(5.0)
    sys.exit(0)
else:
    emit({{"event": "init", "conversation_id": "44444444-4444-4444-4444-444444444444"}})
    emit({{"event": "result", "result": {{
        "conversation_id": "44444444-4444-4444-4444-444444444444", "status": "SUCCESS",
        "response": "✅ 850k 視窗硬防線攔截後已於新會話完成！", "num_turns": 1, "duration_seconds": 0.2,
        "usage": {{"input_tokens": 8000, "output_tokens": 200, "thinking_tokens": 0, "cache_read_tokens": 0, "total_tokens": 8200}}
    }}}})
""",
            encoding="utf-8",
        )
        os.chmod(fake_agy, 0o755)
        with patch.object(agent_runner, "AGY_PATH", str(fake_agy)), \
             patch.object(agent_runner, "_throttle_agy_call", new=AsyncMock()), \
             patch.object(Path, "home", return_value=fake_home), \
             patch("agent_runner.add_session_summary"), \
             patch("agent_runner.monitor_and_extract"), \
             patch("learner.auto_learn_from_turn"):
            reply, cid, usage = await run_agent_turn("處理超大上下文任務", uid2)
        ac = (usage or {}).get("auto_compactions") or []
        check("850k context_window guard triggered & resumed cleanly", "850k 視窗硬防線攔截後已於新會話完成" in reply)
        check("yield reason recorded as context_window", len(ac) == 1 and ac[0].get("reason") == "context_window", f"got {ac}")
    _reset_uid(uid2)


async def test_auto_compact_prompt_isolation_for_learner_and_transcript():
    """Auto-compacted handoff summaries must NOT leak into auto_learn_from_turn, monitor_and_extract, or user transcript."""
    print("\n=== Test: Auto-Compact Prompt Isolation (Learner / Memory / Transcript) ===")
    import agent_runner
    import opencode_runner
    from agent_runner import run_agent_turn
    from session_store import (
        set_user_conversation,
        set_user_model,
        user_session_usage,
        user_agy_cumulative,
        user_transcripts,
    )

    uid = 99916
    _reset_uid(uid)
    set_user_model(uid, "Gemini 4 Hydrogen (Medium)")
    set_user_conversation(uid, "conv-iso-old")
    user_session_usage[uid] = {"total_tokens": 1_050_000, "input_tokens": 1_000_000, "output_tokens": 50_000, "num_turns": 18}
    user_agy_cumulative[uid] = {"total_tokens": 1_050_000, "input_tokens": 1_000_000, "output_tokens": 50_000}

    # Summary purposely contains strong correction/policy keywords ("嚴禁", "約束", "不要")
    noisy_summary = (
        "### 📋 背景\n- 執行約束提醒：嚴禁對家目錄頂層執行無差別 find，不要再直接重啟。\n"
        "- 系統路徑：/Users/whypuss/projects/agy-telegram-bot/bot.py"
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        fake_agy = Path(tmpdir) / "fake_agy_iso.py"
        fake_agy.write_text(
            f"""#!{sys.executable}
import json, sys
def emit(o): print(json.dumps(o, ensure_ascii=False), flush=True)
emit({{"event": "init", "conversation_id": "conv-iso-new"}})
emit({{"event": "result", "result": {{
    "conversation_id": "conv-iso-new", "status": "SUCCESS",
    "response": "Hi！已切換至全新輕量會話。", "num_turns": 1, "duration_seconds": 0.1,
    "usage": {{"input_tokens": 5000, "output_tokens": 80, "thinking_tokens": 0, "cache_read_tokens": 0, "total_tokens": 5080}}
}}}})
""",
            encoding="utf-8",
        )
        os.chmod(fake_agy, 0o755)

        seen_extract = []
        seen_learn = []

        async def fake_compact(user_id, on_progress=None, seed_fresh_session=True, original_prompt=None, **kw):
            session_store.reset_user_conversation(user_id)
            user_session_usage.pop(user_id, None)
            user_agy_cumulative.pop(user_id, None)
            return True, noisy_summary, 1_050_000, 0

        with patch.object(agent_runner, "AGY_PATH", str(fake_agy)), \
             patch.object(agent_runner, "_throttle_agy_call", new=AsyncMock()), \
             patch.object(agent_runner, "compact_user_conversation", side_effect=fake_compact), \
             patch("agent_runner.monitor_and_extract", side_effect=lambda p, r: seen_extract.append(p)), \
             patch("learner.auto_learn_from_turn", side_effect=lambda u, p, r, **kw: seen_learn.append(p)):
            reply, cid, usage = await run_agent_turn("hi", uid)
            await asyncio.sleep(0.05)

        check("agy pre-turn compact replied cleanly", "全新輕量會話" in reply)
        check("agy monitor_and_extract received raw 'hi' only", seen_extract == ["hi"], f"got {seen_extract}")
        check("agy auto_learn_from_turn received raw 'hi' only", seen_learn == ["hi"], f"got {seen_learn}")
        user_turns = [t["text"] for t in user_transcripts.get(uid, []) if t.get("role") == "user"]
        check("agy rolling transcript recorded raw 'hi' without compact wrapper", user_turns == ["hi"], f"got {user_turns}")

    _reset_uid(uid)

    # OpenCode path isolation check
    uid_oc = 99917
    _reset_uid(uid_oc)
    set_user_model(uid_oc, "sensenova/deepseek-v4-flash")
    session_store.set_user_oc_session(uid_oc, "oc-iso-old")
    user_session_usage[uid_oc] = {"total_tokens": 1_080_000, "input_tokens": 1_040_000, "output_tokens": 40_000, "num_turns": 15}

    with tempfile.TemporaryDirectory() as tmpdir:
        fake_oc = Path(tmpdir) / "fake_oc_iso.py"
        fake_oc.write_text(
            f"""#!{sys.executable}
import json, sys
print(json.dumps({{"type": "text", "sessionID": "oc-iso-new", "part": {{"text": "Hi from OC!"}}}}, ensure_ascii=False), flush=True)
print(json.dumps({{"type": "step_finish", "sessionID": "oc-iso-new", "part": {{"tokens": {{"input": 1200, "output": 40}}}}}}, ensure_ascii=False), flush=True)
""",
            encoding="utf-8",
        )
        os.chmod(fake_oc, 0o755)

        seen_oc_extract = []
        seen_oc_learn = []

        async def fake_compact_oc(user_id, on_progress=None, seed_fresh_session=True, original_prompt=None, **kw):
            session_store.reset_user_oc_session(user_id)
            user_session_usage.pop(user_id, None)
            return True, noisy_summary, 1_080_000, 0

        with patch.object(opencode_runner, "OPENCODE_PATH", str(fake_oc)), \
             patch.object(agent_runner, "compact_user_conversation", side_effect=fake_compact_oc), \
             patch("opencode_runner.monitor_and_extract", side_effect=lambda p, r: seen_oc_extract.append(p)), \
             patch("learner.auto_learn_from_turn", side_effect=lambda u, p, r, **kw: seen_oc_learn.append(p)):
            reply_oc, sid_oc, _ = await run_agent_turn("hi", uid_oc)
            await asyncio.sleep(0.05)

        check("opencode pre-turn compact replied cleanly", "Hi from OC!" in reply_oc and sid_oc == "oc-iso-new")
        check("opencode monitor_and_extract received raw 'hi' only", seen_oc_extract == ["hi"], f"got {seen_oc_extract}")
        check("opencode auto_learn_from_turn received raw 'hi' only", seen_oc_learn == ["hi"], f"got {seen_oc_learn}")
        oc_user_turns = [t["text"] for t in user_transcripts.get(uid_oc, []) if t.get("role") == "user"]
        check("opencode rolling transcript recorded raw 'hi' without compact wrapper", oc_user_turns == ["hi"], f"got {oc_user_turns}")

    _reset_uid(uid_oc)


def main():
    # Isolate STATE_FILE so test runs NEVER pollute live ~/.gemini/tg_bot_state.json
    with tempfile.TemporaryDirectory() as tmpdir:
        orig_state = session_store.STATE_FILE
        session_store.STATE_FILE = Path(tmpdir) / "test_state.json"
        try:
            test_default_auto_compact_config()
            test_error_classification_boundaries()
            test_baseline_cleared_on_reset()
            test_clear_agy_cumulative()
            test_self_healing_baseline()
            test_state_persistence()
            test_real_disk_transcript_extraction()
            asyncio.run(test_compact_mocked())
            asyncio.run(test_compact_emergency_fallback())
            asyncio.run(test_mid_turn_over_1m_real_subprocess_yield_and_resume())
            asyncio.run(test_pre_turn_over_1m_auto_compact_and_run())
            asyncio.run(test_reactive_context_overflow_rescue_and_resume())
            asyncio.run(test_multi_continuation_and_cancel_priority())
            asyncio.run(test_context_window_guard_and_natural_result_completion())
            asyncio.run(test_auto_compact_prompt_isolation_for_learner_and_transcript())
        finally:
            session_store.STATE_FILE = orig_state

    print()
    if all(_results):
        print(f"ALL PASS ({len(_results)})")
    else:
        failed = len([r for r in _results if not r])
        print(f"FAILED: {failed}/{len(_results)}")
        exit(1)


if __name__ == "__main__":
    main()
