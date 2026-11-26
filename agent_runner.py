"""
Antigravity CLI (agy) Execution & Process Management Engine.

Features:
- Executes agy CLI turns with conversation persistence (--conversation)
- Asynchronous stderr streaming for real-time progress parsing
- Task cancellation support (terminating and killing running child processes)
- Robust error extraction and timeout handling
"""

import asyncio
import json
import logging
import os
import random
import re
import signal
import time
from pathlib import Path
from typing import Callable, Coroutine, Dict, List, Optional, Tuple

from config import (
    AGY_PATH,
    AGY_TIMEOUT,
    AGY_ADD_WORKSPACE_DIR,
    AUTO_COMPACT_ENABLED,
    AUTO_COMPACT_THRESHOLD,
    AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD,
    AUTO_COMPACT_MAX_CONTINUATIONS,
    DEFAULT_MODEL,
    WORKSPACE_DIR,
    AGENT_SYSTEM_PROMPT,
    OPENCODE_DEFAULT_MODEL,
    is_opencode_model,
)

logger = logging.getLogger("agy-tg-bot.runner")

# Per-line ceiling for subprocess NDJSON streams. Well above any single event a
# turn produces, while still bounding memory if a backend goes haywire.
STREAM_LINE_LIMIT = 32 * 1024 * 1024

from session_store import (
    user_conversations,
    user_models,
    user_session_usage,
    user_last_turn_usage,
    user_lifetime_usage,
    user_agy_cumulative,
    user_transcripts,
    clear_agy_cumulative,
    get_user_model,
    set_user_model,
    get_user_conversation,
    set_user_conversation,
    reset_user_conversation,
    get_user_usage_summary,
    append_transcript,
    build_handoff_context,
    get_user_oc_model,
    get_user_oc_session,
    reset_user_oc_session,
    clear_transcript,
    save_state,
)
from memory_manager import build_memory_context, monitor_and_extract, add_entry, add_session_summary

# User ID -> Active subprocess
_active_processes: Dict[int, asyncio.subprocess.Process] = {}

# Users currently inside a multi-step / auto-compacting run_agent_turn lifecycle.
# Keeps is_user_task_running() True during the brief window between terminating
# a saturated subprocess, compacting memory, and launching the continuation turn.
_active_turn_users: set = set()

# Users whose running process was deliberately terminated via _cancel_agy_task
# (user cancel / correction steer). Used to convert the resulting non-zero
# exit into asyncio.CancelledError instead of a spurious "執行失敗" message.
_cancelled_users: set = set()

# User ID -> Last known agy cumulative usage (agy-only baseline for turn deltas,
# backed by session_store.user_agy_cumulative)
_agy_last_cumulative = user_agy_cumulative

# User ID -> Backend that served the last turn ("agy" | "opencode" | "agy+fallback")
_last_backend: Dict[int, str] = {}


def get_last_backend(user_id: int) -> str:
    """Return which backend served the user's last turn."""
    return _last_backend.get(user_id, "opencode" if is_opencode_model(get_user_model(user_id)) else "agy")


def is_user_task_running(user_id: int) -> bool:
    """Check if a task is currently executing for a user."""
    if user_id in _active_turn_users:
        return True
    proc = _active_processes.get(user_id)
    if proc is not None and proc.returncode is None:
        return True
    try:
        from opencode_runner import is_oc_task_running
        return is_oc_task_running(user_id)
    except Exception:
        return False


async def cancel_user_task(user_id: int) -> bool:
    """Cancel and terminate any currently running task for the specified user."""
    was_in_turn = user_id in _active_turn_users
    if was_in_turn:
        _cancelled_users.add(user_id)
    cancelled = await _cancel_agy_task(user_id)
    try:
        from opencode_runner import cancel_oc_task
        if await cancel_oc_task(user_id):
            cancelled = True
    except Exception:
        pass
    return cancelled or was_in_turn


async def _cancel_agy_task(user_id: int) -> bool:
    """Cancel and terminate any currently running agy task for the specified user."""
    proc = _active_processes.get(user_id)
    if not proc or proc.returncode is not None:
        return False

    logger.info("Cancelling active agy task for user %s (PID %s)", user_id, proc.pid)
    _cancelled_users.add(user_id)
    try:
        proc.terminate()
        # Wait up to 2 seconds for graceful exit, then force kill
        for _ in range(20):
            if proc.returncode is not None:
                break
            await asyncio.sleep(0.1)
        if proc.returncode is None:
            proc.kill()
    except ProcessLookupError:
        pass
    except Exception as e:
        logger.warning("Error terminating process for user %s: %s", user_id, e)
    finally:
        _active_processes.pop(user_id, None)
    return True


# ---------------------------------------------------------------------------
# Progress Parser Helper
# ---------------------------------------------------------------------------

def _get_step_thinking(conv_id: Optional[str], step_index: Optional[int]) -> Optional[str]:
    """Retrieve the thinking text for a specific step from transcript files."""
    if not conv_id:
        return None
    log_dir = os.path.expanduser(f"~/.gemini/antigravity-cli/brain/{conv_id}/.system_generated/logs")
    target_file = os.path.join(log_dir, "transcript_full.jsonl")
    if not os.path.exists(target_file):
        target_file = os.path.join(log_dir, "transcript.jsonl")
    if not os.path.exists(target_file):
        return None
    try:
        with open(target_file, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                    if step_index is not None:
                        if d.get("step_index") == step_index and d.get("thinking"):
                            return d["thinking"].strip()
                    elif d.get("thinking"):
                        return d["thinking"].strip()
                except Exception:
                    continue
    except Exception as e:
        logger.debug("Failed reading step thinking: %s", e)
    return None


def _parse_step_update_to_indicator(su: dict) -> Optional[str]:
    """Parse an agy stream-json step_update event into a user-friendly indicator string."""
    if not isinstance(su, dict):
        return None

    step_type = su.get("step_type")
    state = su.get("state")  # "ACTIVE" or "DONE"
    dur = su.get("duration_seconds")

    if step_type == "tool":
        tool_name = su.get("tool_name") or ""
        tool_info = su.get("tool_info") or {}
        params = tool_info.get("parameters") or {}

        # Tool specific formatting
        if tool_name == "run_command":
            cmd = params.get("CommandLine", "").strip()
            if len(cmd) > 45:
                cmd = cmd[:42] + "..."
            desc = f"執行終端指令 `{cmd}`" if cmd else "執行終端指令"
        elif tool_name == "view_file":
            path = os.path.basename(params.get("AbsolutePath", "")) or params.get("AbsolutePath", "")
            desc = f"讀取檔案 `{path}`" if path else "讀取檔案"
        elif tool_name in ("replace_file_content", "sed_file", "multi_replace_file_content"):
            path = os.path.basename(params.get("TargetFile", "")) or params.get("TargetFile", "")
            desc = f"編輯修改檔案 `{path}`" if path else "編輯修改檔案"
        elif tool_name == "write_to_file":
            path = os.path.basename(params.get("TargetFile", "")) or params.get("TargetFile", "")
            desc = f"寫入/建立檔案 `{path}`" if path else "寫入/建立檔案"
        elif tool_name == "list_dir":
            path = os.path.basename(params.get("DirectoryPath", "")) or params.get("DirectoryPath", "")
            desc = f"瀏覽目錄清單 `{path}`" if path else "瀏覽目錄清單"
        elif tool_name in ("grep_search", "find_by_name"):
            query = params.get("Query") or params.get("Pattern") or ""
            if len(query) > 35:
                query = query[:32] + "..."
            desc = f"檢索代碼/檔案 `{query}`" if query else "檢索代碼/檔案"
        elif tool_name in ("search_web", "read_url_content"):
            q = params.get("query") or params.get("Url") or ""
            if len(q) > 35:
                q = q[:32] + "..."
            desc = f"聯網搜尋檢索 `{q}`" if q else "聯網搜尋檢索"
        elif tool_name in ("invoke_subagent", "define_subagent"):
            desc = "調度多代理子任務 (Subagent)"
        elif tool_name == "schedule":
            desc = "排程任務設定"
        elif tool_name == "generate_image":
            desc = "生成繪製圖片"
        elif tool_name.startswith("browser_"):
            desc = f"調用無頭瀏覽器 ({tool_name})"
        else:
            desc = f"調用工具 `{tool_name}`"

        if state == "ACTIVE":
            return f"▶ 🔧 {desc}"
        elif state == "DONE":
            dur_str = f" ({dur:.1f}s)" if (dur is not None and dur > 0.05) else ""
            return f"✓ 🔧 {desc}{dur_str}"

    elif step_type == "agent_response":
        if state == "ACTIVE":
            if su.get("text_delta"):
                return "▶ 📝 正在生成回答..."
            else:
                return "▶ 🧠 深度思考分析與步驟規劃..."
        elif state == "DONE":
            dur = su.get("duration_seconds")
            dur_str = f" ({dur:.1f}s)" if (dur is not None and dur > 0.05) else ""
            th_tok = (su.get("usage") or {}).get("thinking_tokens", 0)
            if th_tok > 0:
                conv_id = su.get("conversation_id")
                step_idx = su.get("step_index")
                th_text = _get_step_thinking(conv_id, step_idx)
                if not th_text and conv_id:
                    th_text = _extract_last_thinking(conv_id)
                if th_text:
                    th_clean = re.sub(r'```[\s\S]*?```', '', th_text).strip()
                    if len(th_clean) > 300:
                        th_clean = th_clean[:290] + "..."
                    return f"✓ 🧠 思考過程{dur_str}：\n{th_clean}"
                return f"✓ 🧠 深度思考完成{dur_str}"
            elif su.get("text_delta"):
                return f"✓ 📝 回答生成完畢{dur_str}"
            else:
                return f"✓ 📋 步驟規劃完成{dur_str}"

    return None


def _parse_stderr_line_to_indicator(line: str) -> Optional[str]:
    """Parse a single stderr line from agy into a user-friendly status indicator (fallback)."""
    if not line or not line.strip():
        return None
    
    # Skip noisy HTTP logging
    if "httpx" in line or ("202" in line and "POST" in line):
        return None

    line_clean = line.strip()
    line_lower = line_clean.lower()

    if "tool" in line_lower or "executing" in line_lower or "running" in line_lower:
        return f"🔧 {line_clean[:90]}"
    elif "search" in line_lower:
        return f"🔍 {line_clean[:90]}"
    elif "file" in line_lower or "read" in line_lower or "writ" in line_lower or "edit" in line_lower:
        return f"📄 {line_clean[:90]}"
    elif "think" in line_lower or "reason" in line_lower or "plan" in line_lower:
        return f"🧠 {line_clean[:90]}"
    elif "error" in line_lower or "warn" in line_lower or "fail" in line_lower:
        return f"⚠️ {line_clean[:90]}"
    elif len(line_clean) > 0 and not line_clean.startswith("{"):
        return f"▸ {line_clean[:90]}"

    return None


def _translate_thinking_to_zh_tw(text: str) -> str:
    """Ensure thinking text is rendered in Traditional Chinese."""
    if not text or not text.strip():
        return text
    # Check if text is predominantly English/Latin letters (>25% ascii alphabetic)
    ascii_letters = sum(1 for c in text if c.isascii() and c.isalpha())
    if ascii_letters / max(1, len(text)) < 0.25:
        return text  # Already Chinese
    try:
        import httpx
        import urllib.parse
        chunks = text.split("\n\n")
        translated_chunks = []
        for chunk in chunks:
            chunk_s = chunk.strip()
            if not chunk_s:
                continue
            p_letters = sum(1 for c in chunk_s if c.isascii() and c.isalpha())
            if p_letters / max(1, len(chunk_s)) < 0.25:
                translated_chunks.append(chunk_s)
                continue
            encoded = urllib.parse.quote(chunk_s)
            url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=zh-TW&dt=t&q={encoded}"
            resp = httpx.get(url, timeout=3.5)
            if resp.status_code == 200:
                data = resp.json()
                t_para = "".join(seg[0] for seg in data[0] if seg[0]).strip()
                translated_chunks.append(t_para if t_para else chunk_s)
            else:
                translated_chunks.append(chunk_s)
        return "\n\n".join(translated_chunks)
    except Exception as e:
        logger.debug("Failed translating thinking: %s", e)
        return text


BOILERPLATE_PATTERNS = [
    r'task[_ ]state',
    r'任務狀態',
    r'專案狀態',
    r'狀態檔',
    r'指定文件',
    r'操作守則',
    r'系統說明和協議規範',
    r'protocol specification',
    r'system instruction',
    r'程式碼修剪原則',
    r'最小關聯測試',
    r'tool code',
    r'checkpoint',
    r'不涉及假設',
    r'依循指定',
    r'檢查可用技能',
    r'檢查git狀態和差異',
    r'確保程式碼庫的整潔',
    r'token-efficient',
    r'memory-context',
    r'working memory',
]


def _clean_sentence_noise(text: str) -> str:
    """Filter out internal instructions and protocol boilerplate at sentence level."""
    sentences = re.split(r'([。！？!?\n]+|(?<=[a-zA-Z0-9])\.\s+)', text)
    out = []
    for i in range(0, len(sentences) - 1, 2):
        s = sentences[i].strip()
        sep = sentences[i + 1]
        if not s:
            continue
        s_lower = s.lower()
        if any(re.search(pat, s_lower) for pat in BOILERPLATE_PATTERNS):
            continue
        out.append(s + sep)
    if len(sentences) % 2 == 1 and sentences[-1].strip():
        s = sentences[-1].strip()
        if not any(re.search(pat, s.lower()) for pat in BOILERPLATE_PATTERNS):
            out.append(s)
    return "".join(out).strip()


def _clean_and_dedup_thinking(raw_chunks: list[str]) -> Optional[str]:
    """Clean boilerplate noise, deduplicate repeated steps, and synthesize true thinking."""
    if not raw_chunks:
        return None

    cleaned_chunks = []
    for c in raw_chunks:
        c_no_code = re.sub(r'```[\s\S]*?```', '', c).strip()
        c_clean = _clean_sentence_noise(c_no_code)
        if c_clean and len(c_clean) >= 8:
            cleaned_chunks.append(c_clean)

    if not cleaned_chunks:
        return None

    # Single or two-step runs: return clean paragraphs directly
    if len(cleaned_chunks) <= 2:
        seen_hashes = set()
        paras = []
        for c in cleaned_chunks:
            for p in c.split("\n\n"):
                p = p.strip()
                if not p:
                    continue
                p_sub = re.sub(r'^(?:Initial assessment|初步評估|Approach)[:：]\s*', '', p, flags=re.IGNORECASE)
                norm = re.sub(r'[^\w\u4e00-\u9fa5]', '', p_sub.lower())[:40]
                if norm in seen_hashes:
                    continue
                seen_hashes.add(norm)
                paras.append(p)
        joined = "\n\n".join(paras) if paras else None
        return _translate_thinking_to_zh_tw(joined) if joined else None

    # Multi-step runs (> 2 chunks): synthesize initial planning, substantive findings, and final conclusion
    initial_paras = [p.strip() for p in cleaned_chunks[0].split("\n\n") if len(p.strip()) >= 12]
    final_paras = [p.strip() for p in cleaned_chunks[-1].split("\n\n") if len(p.strip()) >= 12]

    substantive_findings = []
    seen_hashes = set()
    for p in initial_paras + final_paras:
        norm = re.sub(r'[^\w\u4e00-\u9fa5]', '', p.lower())[:30]
        seen_hashes.add(norm)

    for chunk in cleaned_chunks[1:-1]:
        for p in chunk.split("\n\n"):
            p = p.strip()
            if len(p) < 40:
                continue
            if re.search(r'^(?:需要|接著|下一步|準備)(?:檢查|查看|確認|探索|檢視)', p):
                continue
            if re.search(r'^(?:了解|確認|分析)?(?:用戶|使用者)(?:要求|詢問|希望|需要|提問)', p):
                continue
            norm = re.sub(r'[^\w\u4e00-\u9fa5]', '', p.lower())[:30]
            if norm in seen_hashes:
                continue

            # Anti-repetition: filter semantic duplicate findings
            words = set(re.findall(r'\w+', p.lower()))
            is_dup = False
            for existing in substantive_findings:
                exist_words = set(re.findall(r'\w+', existing.lower()))
                if words and exist_words:
                    overlap = len(words & exist_words) / max(len(words), len(exist_words))
                    if overlap > 0.65:
                        is_dup = True
                        break
            if is_dup:
                continue

            seen_hashes.add(norm)
            substantive_findings.append(p)
            # Cap findings at 3 items to avoid repetitive thinking clutter
            if len(substantive_findings) >= 3:
                break
        if len(substantive_findings) >= 3:
            break

    sections = []
    if initial_paras:
        sections.append("【需求分析與規劃】\n" + "\n".join(initial_paras[:2]))
    if substantive_findings:
        sections.append("【關鍵發現與進展】\n" + "\n".join(substantive_findings))
    if final_paras:
        sections.append("【推演結論與行動】\n" + "\n".join(final_paras[:2]))

    raw_synthesis = "\n\n".join(sections) if sections else None
    if not raw_synthesis:
        return None
    # Fast single-shot translation on the synthesized text only
    return _translate_thinking_to_zh_tw(raw_synthesis)


def _extract_last_thinking(conv_id: Optional[str]) -> Optional[str]:
    """
    Extract the thinking/reasoning chain from the latest turn of an agy session
    so it can be displayed directly in Telegram unfolded and in Traditional Chinese.
    """
    if not conv_id:
        return None
    log_dir = os.path.expanduser(f"~/.gemini/antigravity-cli/brain/{conv_id}/.system_generated/logs")
    target_file = os.path.join(log_dir, "transcript_full.jsonl")
    if not os.path.exists(target_file):
        target_file = os.path.join(log_dir, "transcript.jsonl")
    if not os.path.exists(target_file):
        return None

    current_turn_thinking: list[str] = []
    try:
        with open(target_file, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    step = json.loads(line)
                    st = step.get("type")
                    if st == "USER_INPUT":
                        current_turn_thinking.clear()
                    elif st == "PLANNER_RESPONSE" and step.get("thinking"):
                        t = step["thinking"].strip()
                        if t:
                            current_turn_thinking.append(t)
                except Exception:
                    continue
    except Exception as e:
        logger.debug("Failed reading transcript thinking: %s", e)

    return _clean_and_dedup_thinking(current_turn_thinking)


extract_last_thinking = _extract_last_thinking


def _extract_last_response_from_transcript(conv_id: Optional[str]) -> Optional[str]:
    """
    Extract the final assistant response text from transcript_full.jsonl or transcript.jsonl
    when stdout streaming was severed, aborted, or missed the result event.
    """
    if not conv_id:
        return None
    log_dir = os.path.expanduser(f"~/.gemini/antigravity-cli/brain/{conv_id}/.system_generated/logs")
    target_file = os.path.join(log_dir, "transcript_full.jsonl")
    if not os.path.exists(target_file):
        target_file = os.path.join(log_dir, "transcript.jsonl")
    if not os.path.exists(target_file):
        return None

    last_content = None
    try:
        with open(target_file, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    step = json.loads(line)
                    st = step.get("type")
                    if st == "USER_INPUT":
                        last_content = None
                    elif st == "PLANNER_RESPONSE" and step.get("content"):
                        c = step["content"].strip()
                        if c:
                            last_content = c
                except Exception:
                    continue
    except Exception as e:
        logger.debug("Failed reading transcript response: %s", e)

    return last_content


extract_last_response_from_transcript = _extract_last_response_from_transcript


def _strip_system_wrappers(text: str) -> str:
    """Strip injected protocol/memory wrapper prefixes to recover clean user task text."""
    if not text:
        return ""
    s = text.strip()
    # Strip <memory-context>...</memory-context>
    s = re.sub(r"<memory-context>[\s\S]*?</memory-context>\s*", "", s)
    # Strip leading [系統指示: ...] or [執行守則：...] wrapper lines
    s = re.sub(r"^\[系統指示:[\s\S]*?\]\s*", "", s)
    s = re.sub(r"^\[執行守則：[\s\S]*?\]\s*", "", s)
    return s.strip()


def _format_tool_call_brief(tc: dict) -> Optional[str]:
    """Render one transcript tool_call entry into a concise action description."""
    if not isinstance(tc, dict):
        return None
    name = tc.get("name") or tc.get("tool_name") or ""
    if not name:
        return None
    args = tc.get("arguments") or tc.get("args") or tc.get("parameters") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            args = {}
    if not isinstance(args, dict):
        args = {}

    target = ""
    if name == "run_command":
        cmd = str(args.get("CommandLine") or args.get("command") or "").strip().replace("\n", " ")
        target = cmd[:100] + ("..." if len(cmd) > 100 else "")
    elif name in ("edit_file", "write_file", "read_file", "view_file", "replace_file_content", "write_to_file"):
        path = str(args.get("Path") or args.get("AbsolutePath") or args.get("TargetFile") or "").strip()
        target = path
    elif name in ("search_web", "grep_search", "find_by_name"):
        q = str(args.get("query") or args.get("Query") or args.get("Pattern") or "").strip()
        target = q[:80]
    else:
        for k in ("Path", "path", "CommandLine", "Url", "url", "ToolName", "Action", "action", "Role"):
            v = args.get(k)
            if v:
                target = f"{k}={str(v)[:60]}"
                break

    return f"{name}({target})" if target else name


def _extract_transcript_work_state(conv_id: Optional[str]) -> dict:
    """
    Parse agy's on-disk transcript.jsonl to recover structured work-in-progress state:
    - latest CHECKPOINT summary (if agy created one internally)
    - recent USER_INPUT task requests
    - completed tool calls since the last USER_INPUT (what files/commands already ran)
    - recent PLANNER_RESPONSE thinking & final content
    - unresolved tool/step errors in the current turn
    """
    state = {
        "latest_checkpoint": "",
        "user_prompts": [],
        "completed_actions": [],
        "recent_thinking": [],
        "last_response": "",
        "recent_errors": [],
        "step_count": 0,
        "max_context_window": 0,
    }
    if not conv_id:
        return state

    log_dir = Path.home() / ".gemini" / "antigravity-cli" / "brain" / conv_id / ".system_generated" / "logs"
    target_file = log_dir / "transcript.jsonl"
    if not target_file.exists():
        target_file = log_dir / "transcript_full.jsonl"
    if not target_file.exists():
        return state

    try:
        with open(target_file, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    step = json.loads(line)
                except Exception:
                    continue
                if not isinstance(step, dict):
                    continue
                st = step.get("type")
                if st == "CHECKPOINT":
                    cp_content = str(step.get("content") or "").strip()
                    if cp_content:
                        state["latest_checkpoint"] = cp_content[:2500]
                elif st == "USER_INPUT":
                    raw_u = str(step.get("content") or "").strip()
                    clean_u = _strip_system_wrappers(raw_u)
                    if clean_u:
                        state["user_prompts"].append(clean_u[:1200])
                        if len(state["user_prompts"]) > 4:
                            state["user_prompts"].pop(0)
                    # Reset current-turn tracking on each new user prompt
                    state["completed_actions"].clear()
                    state["recent_thinking"].clear()
                    state["recent_errors"].clear()
                    state["last_response"] = ""
                    state["step_count"] = 0
                elif st == "PLANNER_RESPONSE":
                    state["step_count"] += 1
                    it = step.get("input_tokens") or 0
                    ct = step.get("cache_read_tokens") or 0
                    if isinstance(it, int) and isinstance(ct, int):
                        state["max_context_window"] = max(state["max_context_window"], it + ct)
                    th = str(step.get("thinking") or "").strip()
                    if th:
                        state["recent_thinking"].append(th[:900])
                        if len(state["recent_thinking"]) > 2:
                            state["recent_thinking"].pop(0)
                    c = str(step.get("content") or "").strip()
                    if c:
                        state["last_response"] = c[:2000]
                    tcs = step.get("tool_calls") or []
                    if isinstance(tcs, list):
                        for tc in tcs:
                            brief = _format_tool_call_brief(tc)
                            if brief:
                                state["completed_actions"].append(brief)
                                if len(state["completed_actions"]) > 35:
                                    state["completed_actions"].pop(0)
                elif step.get("status") == "ERROR" and step.get("error"):
                    err_s = str(step.get("error")).strip()
                    if err_s:
                        state["recent_errors"].append(err_s[:300])
                        if len(state["recent_errors"]) > 5:
                            state["recent_errors"].pop(0)
    except Exception as e:
        logger.debug("Failed extracting transcript work state for %s: %s", conv_id, e)

    return state


def _extract_emergency_summary_from_disk(
    user_id: int,
    conv_id: Optional[str],
    original_prompt: Optional[str] = None,
) -> Optional[str]:
    """
    Structured disk-backed checkpoint extractor for both mid-turn auto-compaction
    and emergency recovery when live model summarization fails or would overflow.
    Synthesizes task_state.md, agy's transcript.jsonl work trace, rolling transcripts,
    and SESSIONS.md into a compact, high-signal handoff summary.
    """
    parts = []

    # 1. Project & Task State
    task_state_path = Path.home() / ".antigravity" / "task_state.md"
    if task_state_path.exists():
        try:
            ts = task_state_path.read_text(encoding="utf-8").strip()
            if ts:
                parts.append(f"### 📋 當前項目與任務狀態 (task_state.md)\n{ts[:2500]}")
        except Exception as e:
            logger.debug("Failed reading task_state.md: %s", e)

    # 2. Structured in-flight work state from agy transcript.jsonl
    work_state = _extract_transcript_work_state(conv_id)

    if work_state["latest_checkpoint"]:
        parts.append(f"### 🧩 歷史階段摘要 (Transcript Checkpoint)\n{work_state['latest_checkpoint'][:2000]}")

    if work_state["user_prompts"]:
        recent_reqs = "\n".join(f"- {p[:400]}" for p in work_state["user_prompts"][-3:])
        parts.append(f"### 🎯 近期使用者指令脈絡\n{recent_reqs}")
    elif original_prompt:
        parts.append(f"### 🎯 當前目標任務\n{original_prompt[:1000]}")

    if work_state["completed_actions"]:
        actions_md = "\n".join(f"- {a}" for a in work_state["completed_actions"][-25:])
        parts.append(
            f"### 🔧 本輪斷點前已執行的工具操作（共 {work_state['step_count']} 個推理步，列出最近 {min(len(work_state['completed_actions']), 25)} 步）\n"
            f"{actions_md}"
        )

    if work_state["recent_thinking"]:
        th_md = "\n\n".join(work_state["recent_thinking"][-2:])
        parts.append(f"### 🧠 斷點前最新推理進度與計畫\n{th_md[:1600]}")

    if work_state["recent_errors"]:
        err_md = "\n".join(f"- {e}" for e in work_state["recent_errors"][-3:])
        parts.append(f"### ⚠️ 斷點前近期遭遇之錯誤（待確認是否已修復）\n{err_md}")

    # 3. Last Completed Response from Transcript
    last_resp = work_state["last_response"] or _extract_last_response_from_transcript(conv_id)
    if last_resp:
        parts.append(f"### ✅ 最近已完成之產出與結論\n{last_resp[:1800]}")

    # 4. Recent rolling transcript entries (especially useful for OpenCode sessions)
    rolling = user_transcripts.get(user_id) or []
    if rolling and not work_state["completed_actions"]:
        rec_lines = []
        for entry in rolling[-4:]:
            role = "用戶" if entry.get("role") == "user" else "助手"
            rec_lines.append(f"[{role}] {str(entry.get('text') or '')[:450]}")
        if rec_lines:
            parts.append("### 💬 近期會話紀錄摘錄\n" + "\n\n".join(rec_lines))

    # 5. Previous Session Context if available
    try:
        from memory_manager import read_entries
        sessions = read_entries("sessions")
        if sessions:
            last_sess = sessions[-1].strip()
            if last_sess:
                parts.append(f"### 🔍 前次會話重點備忘\n{last_sess[:1200]}")
    except Exception:
        pass

    if not parts:
        return None

    return (
        "【系統自動提煉之斷點上下文記憶】\n"
        "（由本機磁碟工作軌跡、task_state.md 與會話快照精準萃取，保留實質進度與已執行步驟）\n\n"
        + "\n\n".join(parts)
    )


# ---------------------------------------------------------------------------
# Core Execution Engine
# ---------------------------------------------------------------------------
_AGY_MIN_INTERVAL_SECONDS = float(os.getenv("AGY_MIN_INTERVAL_SECONDS", "2.5"))
_AGY_COOLDOWN_BASE_SECONDS = 30.0
_AGY_COOLDOWN_MAX_SECONDS = 300.0
_agy_rate_lock: Optional[asyncio.Lock] = None
_last_agy_call_ts: float = 0.0
_agy_cooldown_until: float = 0.0
_agy_consecutive_rate_limits: int = 0


def _is_context_overflow_error(text: str) -> bool:
    """Return True if error text indicates context length / token window exhaustion."""
    if not text:
        return False
    t = text.lower()
    overflow_markers = (
        "context length",
        "context window",
        "context_length_exceeded",
        "maximum context",
        "prompt is too long",
        "input is too long",
        "too many tokens",
        "token limit",
        "exceeds the maximum",
        "exceeds context",
        "context saturation",
        "conversation is too long",
        "input token count",
        "maximum prompt length",
        "payload too large",
        "request entity too large",
        "context size",
        "exceeded maximum",
        "413",
    )
    if any(k in t for k in overflow_markers):
        return True
    return False


def _is_rate_limit_error(text: str) -> bool:
    """Return True if the error text indicates API rate limiting or quota/capacity exhaustion."""
    if not text:
        return False
    if _is_context_overflow_error(text):
        return False
    t = text.lower()
    return any(k in t for k in (
        "429",
        "resource_exhausted",
        "resource exhausted",
        "rate limit",
        "ratelimit",
        "too many requests",
        "quota exceeded",
        "quota_exceeded",
        "individual quota reached",
        "high demand",
        "model_capacity_exhausted",
        "overloaded",
    ))


def get_agy_cooldown_remaining() -> float:
    """Return remaining seconds in the adaptive agy rate-limit cooldown, or 0.0."""
    rem = _agy_cooldown_until - time.monotonic()
    return rem if rem > 0.0 else 0.0


def _record_agy_rate_limit() -> float:
    """Trigger exponential backoff cooldown after a 429/rate-limit error; return cooldown seconds."""
    global _agy_cooldown_until, _agy_consecutive_rate_limits
    _agy_consecutive_rate_limits += 1
    backoff = min(
        _AGY_COOLDOWN_MAX_SECONDS,
        _AGY_COOLDOWN_BASE_SECONDS * (2 ** (_agy_consecutive_rate_limits - 1)),
    )
    jitter = random.uniform(1.0, 5.0)
    duration = backoff + jitter
    _agy_cooldown_until = time.monotonic() + duration
    logger.warning(
        "agy rate-limit circuit breaker triggered (#%d): cooling down for %.1fs",
        _agy_consecutive_rate_limits,
        duration,
    )
    return duration


def _reset_agy_rate_limit() -> None:
    """Clear rate-limit streak after a successful agy turn."""
    global _agy_cooldown_until, _agy_consecutive_rate_limits
    _agy_consecutive_rate_limits = 0
    _agy_cooldown_until = 0.0


async def _throttle_agy_call() -> None:
    """Enforce a minimum interval with jitter between consecutive agy CLI invocations."""
    global _agy_rate_lock, _last_agy_call_ts
    if _agy_rate_lock is None:
        _agy_rate_lock = asyncio.Lock()
    async with _agy_rate_lock:
        loop = asyncio.get_running_loop()
        now = loop.time()
        elapsed = now - _last_agy_call_ts
        min_gap = _AGY_MIN_INTERVAL_SECONDS + random.uniform(0.2, 0.8)
        if elapsed < min_gap:
            await asyncio.sleep(min_gap - elapsed)
        _last_agy_call_ts = loop.time()


async def _run_agy_turn(
    prompt: str,
    user_id: int,
    on_progress: Optional[Callable[[str], Coroutine]] = None,
    on_learn_notify: Optional[Callable[[str], Coroutine]] = None,
    *,
    internal_call: bool = False,
    allow_mid_turn_yield: bool = False,
    auto_compact_threshold: Optional[int] = None,
    context_window_threshold: Optional[int] = None,
    turn_meta: Optional[dict] = None,
    timeout_override: Optional[int] = None,
    raw_user_prompt: Optional[str] = None,
) -> Tuple[str, Optional[str], Optional[dict]]:
    """
    Execute a turn of the Antigravity Agent for a user (agy backend only).

    Supports live per-step token monitoring and graceful tool-safe mid-turn
    yielding when cumulative session tokens exceed auto_compact_threshold
    (default: 1,000,000) or single-step context window nears hard limits.

    Returns:
        (response_text, new_conversation_id, turn_usage)
    """
    cooldown_rem = get_agy_cooldown_remaining()
    if cooldown_rem > 15.0:
        logger.warning("Skipping agy turn: rate-limit cooldown active (%.1fs remaining)", cooldown_rem)
        return (
            f"⏳ **Antigravity API 處於風控冷卻中（剩餘約 {int(cooldown_rem)} 秒）**\n"
            "為避免連續觸發 429 限流風控，系統已暫停請求。\n"
            "💡 請稍候再試，或使用 `/model` 切換至本地 OpenCode 模型繼續。",
            None,
            None,
        )
    if cooldown_rem > 0.0:
        if on_progress:
            try:
                await on_progress(f"⏳ 風控冷卻中，等待 {int(cooldown_rem) + 1} 秒後執行...")
            except Exception:
                pass
        await asyncio.sleep(cooldown_rem)

    await _throttle_agy_call()
    model = get_user_model(user_id)
    # Guard: never pass an OpenCode model id to the agy CLI (can happen when
    # compacting an agy session while the user's active model is OpenCode).
    if is_opencode_model(model):
        model = DEFAULT_MODEL
    conv_id = get_user_conversation(user_id)

    eff_timeout = timeout_override if (timeout_override and timeout_override > 0) else AGY_TIMEOUT
    eff_tok_threshold = (
        auto_compact_threshold if auto_compact_threshold is not None else AUTO_COMPACT_THRESHOLD
    )
    eff_ctx_threshold = (
        context_window_threshold
        if context_window_threshold is not None
        else AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD
    )
    if eff_tok_threshold > 0 and eff_ctx_threshold > eff_tok_threshold:
        eff_ctx_threshold = eff_tok_threshold

    pre_turn_session_total = 0
    if conv_id:
        pre_turn_session_total = max(
            user_session_usage.get(user_id, {}).get("total_tokens", 0),
            user_agy_cumulative.get(user_id, {}).get("total_tokens", 0),
        )

    # Hermes Frozen Snapshot Pattern:
    # If starting a fresh session (no conv_id), inject persistent memory context (USER.md + MEMORY.md)
    effective_prompt = prompt
    if not conv_id:
        mem_ctx = build_memory_context()
        if mem_ctx:
            effective_prompt = f"{mem_ctx}\n{prompt}"

        # agy only reads AGENTS.md when --add-dir is passed, and that flag also
        # drags in every skill description (+4,808 tokens). Carry standing
        # instructions here instead — first turn only, so the cached prefix
        # stays byte-identical across the rest of the conversation.
        if AGENT_SYSTEM_PROMPT:
            effective_prompt = f"[系統指示: {AGENT_SYSTEM_PROMPT}]\n{effective_prompt}"
    elif not internal_call:
        # On subsequent turns, reinforce thinking language and autonomous completion
        effective_prompt = (
            "[執行守則：1. 思考過程（thinking）與回覆必須全程使用繁體中文進行實質推理。\n"
            "2. 本回合必須自主連續調用工具執行到底，嚴禁使用「稍後會自動執行/背景處理」等未來時態停下，直到任務全部實質落地並驗證完成。]\n"
            f"{prompt}"
        )

    # Cross-backend handoff: if the user recently chatted on the other backend
    # (e.g. switched model after quota exhaustion), inject those missed turns
    # so this backend continues seamlessly instead of losing memory.
    if not internal_call:
        handoff_ctx = build_handoff_context(user_id, "agy")
        if handoff_ctx:
            effective_prompt = f"{handoff_ctx}\n\n{effective_prompt}"

    cmd = [AGY_PATH]
    cmd.extend(["--print-timeout", f"{eff_timeout}s"])
    cmd.extend(["--dangerously-skip-permissions"])
    cmd.extend(["--output-format", "stream-json"])

    if model:
        cmd.extend(["--model", model])

    if conv_id:
        cmd.extend(["--conversation", conv_id])

    if AGY_ADD_WORKSPACE_DIR and WORKSPACE_DIR and os.path.isdir(WORKSPACE_DIR):
        cmd.extend(["--add-dir", WORKSPACE_DIR])

    # Append prompt to --print
    cmd.append(f"--print={effective_prompt}")

    logger.info("Executing agy for user %s: %s", user_id, " ".join(cmd[:6]))

    # Set up child process environment
    env = {
        **os.environ,
        "PAGER": "cat",
        "PYTHONUNBUFFERED": "1",
    }

    turn_start_ts = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=WORKSPACE_DIR if os.path.isdir(WORKSPACE_DIR) else None,
        env=env,
        # asyncio's default StreamReader limit is 64 KiB. agy emits one NDJSON
        # object per line, and a single line — the result event of a long turn,
        # or a large tool observation — routinely exceeds that. readline() then
        # raises, the stream is abandoned mid-flight, the terminating `result`
        # event never arrives, and the caller falls back to echoing raw stdout.
        # That is how /compact once returned the event stream as its "summary".
        limit=STREAM_LINE_LIMIT,
    )

    _active_processes[user_id] = proc
    if not internal_call:
        _cancelled_users.discard(user_id)
    stderr_lines: list[str] = []
    stdout_raw_lines: list[str] = []
    result_data: dict = {}
    result_event = asyncio.Event()

    # Live per-step token tracking for mid-turn auto-compaction
    live_conv_id: Optional[str] = conv_id
    step_usage_by_idx: Dict[int, dict] = {}
    active_tool_steps: set = set()
    live_session_tokens = pre_turn_session_total
    live_context_window = 0
    threshold_hit = False
    threshold_hit_step_idx = -1
    yield_triggered = False
    yield_reason = ""
    yield_event = asyncio.Event()

    async def _stream_stdout():
        nonlocal live_conv_id, live_session_tokens, live_context_window
        nonlocal threshold_hit, threshold_hit_step_idx, yield_triggered, yield_reason
        while True:
            try:
                line_bytes = await proc.stdout.readline()
            except Exception as e:
                # Never swallow this. Abandoning the stream here means the
                # `result` event is lost and the turn degrades into a raw dump,
                # which looks like a model failure rather than a read failure.
                logger.error("stdout stream aborted for user %s: %s: %s",
                             user_id, type(e).__name__, e)
                break
            if not line_bytes:
                break
            line_str = line_bytes.decode("utf-8", errors="replace").strip()
            if not line_str:
                continue
            stdout_raw_lines.append(line_str)
            try:
                event_obj = json.loads(line_str)
            except Exception:
                continue

            if isinstance(event_obj, dict):
                event_type = event_obj.get("event")
                if event_type == "init":
                    init_cid = event_obj.get("conversation_id")
                    if init_cid:
                        live_conv_id = init_cid
                elif event_type == "step_update":
                    su = event_obj.get("step_update", {})
                    if isinstance(su, dict):
                        su_cid = su.get("conversation_id")
                        if su_cid:
                            live_conv_id = su_cid
                        step_type = su.get("step_type")
                        state = su.get("state")
                        step_idx = su.get("step_index")

                        if step_type == "tool" and step_idx is not None:
                            if state == "ACTIVE":
                                active_tool_steps.add(step_idx)
                            elif state == "DONE":
                                active_tool_steps.discard(step_idx)
                                # Tool-safe yield point #1: all active tools just finished
                                # after the token threshold was already crossed.
                                if (
                                    allow_mid_turn_yield
                                    and threshold_hit
                                    and not active_tool_steps
                                    and not yield_triggered
                                ):
                                    yield_triggered = True
                                    yield_event.set()
                                    logger.info(
                                        "Mid-turn auto-compact tool-safe yield triggered for user %s "
                                        "(reason=%s, live_session=%d, live_ctx=%d)",
                                        user_id, yield_reason, live_session_tokens, live_context_window,
                                    )
                        elif step_type == "agent_response":
                            if state == "ACTIVE":
                                # Tool-safe yield point #2: model is starting a brand-new
                                # reasoning step after threshold was crossed (and no tool is mid-flight).
                                if (
                                    allow_mid_turn_yield
                                    and threshold_hit
                                    and not active_tool_steps
                                    and not yield_triggered
                                    and (step_idx is None or step_idx > threshold_hit_step_idx)
                                ):
                                    yield_triggered = True
                                    yield_event.set()
                                    logger.info(
                                        "Mid-turn auto-compact step-boundary yield triggered for user %s "
                                        "(reason=%s, live_session=%d, live_ctx=%d)",
                                        user_id, yield_reason, live_session_tokens, live_context_window,
                                    )
                            elif state == "DONE":
                                su_usage = su.get("usage")
                                if isinstance(su_usage, dict):
                                    idx_key = step_idx if step_idx is not None else len(step_usage_by_idx)
                                    step_usage_by_idx[idx_key] = su_usage
                                    live_turn_tot = sum(
                                        int(u.get("total_tokens", 0) or 0)
                                        for u in step_usage_by_idx.values()
                                    )
                                    live_session_tokens = pre_turn_session_total + live_turn_tot
                                    step_ctx = int(su_usage.get("input_tokens", 0) or 0) + int(
                                        su_usage.get("cache_read_tokens", 0) or 0
                                    )
                                    live_context_window = max(live_context_window, step_ctx)

                                    if allow_mid_turn_yield and not threshold_hit:
                                        hit_by_total = (
                                            eff_tok_threshold > 0
                                            and live_session_tokens >= eff_tok_threshold
                                        )
                                        hit_by_ctx = (
                                            eff_ctx_threshold > 0
                                            and step_ctx >= eff_ctx_threshold
                                        )
                                        if hit_by_total or hit_by_ctx:
                                            threshold_hit = True
                                            threshold_hit_step_idx = step_idx if step_idx is not None else -1
                                            yield_reason = "session_tokens" if hit_by_total else "context_window"
                                            logger.info(
                                                "Auto-compact threshold reached mid-turn for user %s: "
                                                "session=%d (limit=%d), ctx=%d (limit=%d)",
                                                user_id,
                                                live_session_tokens,
                                                eff_tok_threshold,
                                                step_ctx,
                                                eff_ctx_threshold,
                                            )
                                            if on_progress:
                                                try:
                                                    await on_progress(
                                                        f"📦 上下文達 {live_session_tokens:,} tokens，等待當前步驟落盤後自動壓縮並接續工作..."
                                                    )
                                                except Exception:
                                                    pass

                    indicator = _parse_step_update_to_indicator(su)
                    if indicator and on_progress and not yield_triggered:
                        try:
                            await on_progress(indicator)
                        except Exception:
                            pass
                elif event_type == "result":
                    res = event_obj.get("result", {})
                    if isinstance(res, dict):
                        result_data.update(res)
                    result_event.set()

    async def _stream_stderr():
        while True:
            try:
                line_bytes = await proc.stderr.readline()
            except Exception:
                break
            if not line_bytes:
                break
            decoded = line_bytes.decode("utf-8", errors="replace").rstrip()
            if decoded:
                stderr_lines.append(decoded)
            
            indicator = _parse_stderr_line_to_indicator(decoded)
            if indicator and on_progress and not result_data and not yield_triggered:
                try:
                    await on_progress(indicator)
                except Exception:
                    pass

    stderr_task = asyncio.create_task(_stream_stderr())
    stdout_task = asyncio.create_task(_stream_stdout())

    async def _wait_process_completion():
        proc_wait_task = asyncio.create_task(proc.wait())
        result_wait_task = asyncio.create_task(result_event.wait())
        yield_wait_task = asyncio.create_task(yield_event.wait())
        done, pending = await asyncio.wait(
            [proc_wait_task, result_wait_task, yield_wait_task],
            return_when=asyncio.FIRST_COMPLETED,
        )
        for t in pending:
            t.cancel()

        # If result event was received, the answer and usage are already parsed.
        # Cleanly terminate the subprocess in background and return immediately.
        if result_event.is_set():
            if proc.returncode is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            return

        # If mid-turn auto-compact yield fired at a tool-safe boundary,
        # gracefully terminate the subprocess so disk transcript stays clean.
        if yield_event.is_set():
            if proc.returncode is None:
                try:
                    proc.terminate()
                    for _ in range(20):
                        if proc.returncode is not None:
                            break
                        await asyncio.sleep(0.1)
                    if proc.returncode is None:
                        proc.kill()
                except Exception:
                    pass
            return

        # Otherwise, process exited before result event (fallback / error case).
        # Give streams up to 3.0s to flush remaining buffers for fallback parsing.
        try:
            await asyncio.wait_for(asyncio.gather(stderr_task, stdout_task), timeout=3.0)
        except (asyncio.TimeoutError, Exception):
            pass

    try:
        await asyncio.wait_for(
            _wait_process_completion(),
            timeout=eff_timeout + 15,
        )
    except asyncio.CancelledError:
        logger.info("Task cancelled for user %s", user_id)
        await cancel_user_task(user_id)
        raise
    finally:
        if not stderr_task.done():
            stderr_task.cancel()
        if not stdout_task.done():
            stdout_task.cancel()
        if proc.returncode is None:
            try:
                proc.kill()
            except Exception:
                pass
        _active_processes.pop(user_id, None)

    # Process was deliberately terminated (user cancel / correction steer):
    # surface as a cancellation so the bot layer can stay silent or re-merge,
    # instead of showing a spurious "Exit Code: -15" failure.
    if user_id in _cancelled_users:
        _cancelled_users.discard(user_id)
        logger.info("agy task for user %s terminated by cancellation", user_id)
        raise asyncio.CancelledError()

    # Handle mid-turn tool-safe yield before final result arrived:
    # persist partial token usage & conv_id and hand control back to run_agent_turn
    # for immediate compaction + seamless continuation.
    if yield_triggered and not result_data:
        partial_in = sum(int(u.get("input_tokens", 0) or 0) for u in step_usage_by_idx.values())
        partial_out = sum(int(u.get("output_tokens", 0) or 0) for u in step_usage_by_idx.values())
        partial_think = sum(int(u.get("thinking_tokens", 0) or 0) for u in step_usage_by_idx.values())
        partial_cache = sum(int(u.get("cache_read_tokens", 0) or 0) for u in step_usage_by_idx.values())
        partial_tot = sum(int(u.get("total_tokens", 0) or 0) for u in step_usage_by_idx.values())
        partial_dur = max(0.1, time.monotonic() - turn_start_ts)

        partial_usage = {
            "input_tokens": partial_in,
            "output_tokens": partial_out,
            "thinking_tokens": partial_think,
            "cache_read_tokens": partial_cache,
            "total_tokens": partial_tot,
            "duration_seconds": partial_dur,
        }
        prev_session = user_session_usage.get(user_id, {})
        user_session_usage[user_id] = {
            "input_tokens": prev_session.get("input_tokens", 0) + partial_in,
            "output_tokens": prev_session.get("output_tokens", 0) + partial_out,
            "thinking_tokens": prev_session.get("thinking_tokens", 0) + partial_think,
            "cache_read_tokens": prev_session.get("cache_read_tokens", 0) + partial_cache,
            "total_tokens": max(live_session_tokens, prev_session.get("total_tokens", 0) + partial_tot),
            "num_turns": prev_session.get("num_turns", 0) + 1,
        }
        lifetime = user_lifetime_usage.setdefault(
            user_id,
            {"turns": 0, "total_tokens": 0, "input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0},
        )
        lifetime["total_tokens"] += partial_tot
        lifetime["input_tokens"] += partial_in
        lifetime["output_tokens"] += partial_out
        lifetime["thinking_tokens"] += partial_think

        target_cid = live_conv_id or conv_id
        if target_cid:
            set_user_conversation(user_id, target_cid)
        save_state()

        if turn_meta is not None:
            turn_meta.update({
                "mid_turn_compact": True,
                "context_overflow": False,
                "live_session_tokens": user_session_usage[user_id]["total_tokens"],
                "live_context_window": live_context_window,
                "yield_reason": yield_reason,
                "conv_id": target_cid,
                "error_detail": "",
            })
        return "", target_cid, partial_usage

    stderr_text = "\n".join(stderr_lines)

    response_text = ""
    new_conv_id = None
    turn_usage: Optional[dict] = None

    if result_data:
        response_text = result_data.get("response", "").strip()
        new_conv_id = result_data.get("conversation_id")
        num_turns = result_data.get("num_turns", 1)
        duration = result_data.get("duration_seconds", 0.0)
        raw_usage = result_data.get("usage")
    else:
        # Fallback when the result event was missing. stdout is NDJSON, so
        # json.loads() over the whole buffer always fails once there is more
        # than one line. Recover the result line by line first,
        # and if there is genuinely no result, salvage the streamed text_delta
        # fragments rather than dumping protocol noise.
        stdout_str = "\n".join(stdout_raw_lines).strip()
        recovered, deltas = None, []
        for line in stdout_raw_lines:
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            if obj.get("event") == "result" and isinstance(obj.get("result"), dict):
                recovered = obj["result"]
            elif obj.get("event") == "step_update":
                su = obj.get("step_update") or {}
                frag = su.get("text_delta")
                if frag:
                    deltas.append(frag)
                elif su.get("step_type") == "agent_response" and su.get("content"):
                    deltas.append(su["content"])

        if recovered:
            logger.warning("Recovered result event from raw stdout for user %s", user_id)
            stdout_str = json.dumps(recovered)
            try:
                parsed_json = json.loads(stdout_str)
                if isinstance(parsed_json, dict):
                    response_text = parsed_json.get("response", "").strip()
                    new_conv_id = parsed_json.get("conversation_id")
                    num_turns = parsed_json.get("num_turns", 1)
                    duration = parsed_json.get("duration_seconds", 0.0)
                    raw_usage = parsed_json.get("usage")
                    result_data = parsed_json
            except Exception:
                pass
        elif deltas:
            logger.warning("No result event for user %s; reassembled %d streamed fragments",
                           user_id, len(deltas))
            response_text = "".join(deltas).strip()
            raw_usage = None
        else:
            # Never fallback to dumping raw NDJSON event lines directly to user!
            response_text = ""
            raw_usage = None

    if isinstance(raw_usage, dict):
        input_tokens = raw_usage.get("input_tokens", 0)
        output_tokens = raw_usage.get("output_tokens", 0)
        thinking_tokens = raw_usage.get("thinking_tokens", 0)
        cache_read_tokens = raw_usage.get("cache_read_tokens", 0)
        total_tokens = raw_usage.get("total_tokens", 0)

        # Compute delta for this single turn against the agy-only baseline.
        # (Session totals are updated additively so interleaved OpenCode
        # fallback turns never corrupt agy delta math.)
        baseline = user_agy_cumulative.get(user_id)
        if baseline is None:
            sess = user_session_usage.get(user_id, {})
            if sess.get("total_tokens"):
                baseline = dict(sess)
            else:
                baseline = {"total_tokens": 0, "input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0}
        prev_total = baseline.get("total_tokens", 0)
        prev_input = baseline.get("input_tokens", 0)
        prev_output = baseline.get("output_tokens", 0)
        prev_thinking = baseline.get("thinking_tokens", 0)

        # Self-healing / Session-reset detection:
        # If agy reports fewer cumulative total tokens than our baseline, the
        # session was reset or re-initialized underneath. Discard the stale baseline
        # so we never compute negative delta and clamp turn tokens to 0.
        if total_tokens < prev_total:
            prev_total = 0
            prev_input = 0
            prev_output = 0
            prev_thinking = 0

        turn_input = max(0, input_tokens - prev_input) if prev_total > 0 else input_tokens
        turn_output = max(0, output_tokens - prev_output) if prev_total > 0 else output_tokens
        turn_thinking = max(0, thinking_tokens - prev_thinking) if prev_total > 0 else thinking_tokens
        turn_total = max(0, total_tokens - prev_total) if prev_total > 0 else total_tokens
        user_agy_cumulative[user_id] = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "thinking_tokens": thinking_tokens,
            "total_tokens": total_tokens,
        }

        turn_usage = {
            "input_tokens": turn_input,
            "output_tokens": turn_output,
            "thinking_tokens": turn_thinking,
            "cache_read_tokens": cache_read_tokens,
            "total_tokens": turn_total,
            "duration_seconds": duration,
        }
        user_last_turn_usage[user_id] = turn_usage

        # Update cumulative session usage additively
        prev_session = user_session_usage.get(user_id, {})
        user_session_usage[user_id] = {
            "input_tokens": prev_session.get("input_tokens", 0) + turn_input,
            "output_tokens": prev_session.get("output_tokens", 0) + turn_output,
            "thinking_tokens": prev_session.get("thinking_tokens", 0) + turn_thinking,
            "cache_read_tokens": prev_session.get("cache_read_tokens", 0) + cache_read_tokens,
            "total_tokens": prev_session.get("total_tokens", 0) + turn_total,
            "num_turns": prev_session.get("num_turns", 0) + 1,
        }

        # Update lifetime usage
        lifetime = user_lifetime_usage.setdefault(
            user_id,
            {"turns": 0, "total_tokens": 0, "input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0},
        )
        lifetime["turns"] += 1
        lifetime["total_tokens"] += turn_total
        lifetime["input_tokens"] += turn_input
        lifetime["output_tokens"] += turn_output
        lifetime["thinking_tokens"] += turn_thinking

    # Extract Conversation UUID from stderr logs if not present from JSON
    if not new_conv_id:
        new_conv_id = live_conv_id
    if not new_conv_id:
        for line in stderr_lines:
            if "conversation" in line.lower() or "session" in line.lower():
                match = re.search(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', line)
                if match:
                    new_conv_id = match.group(0)
                    break

    target_conv_id = new_conv_id or conv_id
    if target_conv_id:
        if new_conv_id:
            set_user_conversation(user_id, new_conv_id)
        # Safety fallback: If response_text is missing or looks like raw protocol/NDJSON,
        # recover the real response from the persisted session transcript on disk!
        if not response_text or response_text.lstrip().startswith('{"event":'):
            recovered_resp = _extract_last_response_from_transcript(target_conv_id)
            if recovered_resp:
                logger.info("Recovered response from transcript for user %s, conv %s", user_id, target_conv_id)
                response_text = recovered_resp

        # Avoid duplicate display: only prepend to response_text if no status card callback is active
        if not on_progress and not internal_call and response_text and not response_text.startswith("❌"):
            th = _extract_last_thinking(target_conv_id)
            if th and "思考過程" not in response_text[:120]:
                response_text = f"💭 **思考過程**：\n{th}\n\n---\n\n{response_text}"

    # Guard: NEVER allow raw protocol NDJSON to leak as user-visible response text
    if response_text and response_text.lstrip().startswith('{"event":'):
        logger.error("Raw event stream was about to leak into response_text; suppressing it.")
        response_text = ""

    # Persist session state to local disk immediately (crash/disconnect resilient)
    save_state()

    context_overflow_detected = False
    err_detail = ""

    # Handle error cases
    if not response_text:
        if proc.returncode != 0 or result_data.get("status") == "ERROR":
            err_field = result_data.get("error") or result_data.get("message") or result_data.get("detail") or ""
            err_detail = (err_field or stderr_text or "").strip()
            
            logger.warning("agy exited with code %s. err_detail: %s", proc.returncode, err_detail[:500])
            
            err_lines = [f"❌ **Agent 執行失敗 (Exit Code: {proc.returncode})**"]
            
            # Check for timeout vs context saturation
            sess = user_session_usage.get(user_id, {})
            tot_tok = max(sess.get("total_tokens", 0), live_session_tokens)
            in_tok = sess.get("input_tokens", 0)
            turns = sess.get("num_turns", 0)
            
            if _is_rate_limit_error(err_detail):
                cooldown_secs = _record_agy_rate_limit()
                err_lines = [
                    "⏳ **觸發 API 頻率限制 / 額度風控 (429 / RESOURCE_EXHAUSTED)**",
                    f"• 系統已自動啟動指數退避冷卻：**{int(cooldown_secs)} 秒**，期間將暫緩 Antigravity 請求以保護帳號。",
                    "\n💡 **建議解法：**",
                    "1. 稍候片刻再發送指令",
                    "2. 使用 `/model` 切換至其他模型或本地 OpenCode 免費模型繼續工作",
                ]
            elif _is_context_overflow_error(err_detail):
                context_overflow_detected = True
                err_lines.append(
                    f"\n⚠️ **會話上下文超出模型上限 (Context Overflow)**\n"
                    f"• 當前會話累積：`{tot_tok:,}` tokens (輸入 `{in_tok:,}` / 共 `{turns}` 輪)"
                )
            elif "timeout" in err_detail.lower():
                err_lines.append(
                    f"\n⏰ **執行超時 (Timeout: {eff_timeout}s)**\n"
                    f"• 任務執行耗時達到上限（{eff_timeout // 60} 分鐘），進程已被中止。\n"
                    f"• 期間累計消耗：`{tot_tok:,}` tokens (輸入 `{in_tok:,}` / 共 `{turns}` 輪)\n\n"
                    f"💡 **建議解法：**\n"
                    f"1. 如任務較長可繼續在 .env 調大 AGY_TIMEOUT\n"
                    f"2. 拆分步驟發送，或使用 `/compact` / `/reset` 減少每次步驟的上下文負擔"
                )
            elif tot_tok > 150000 or in_tok > 150000 or turns > 40:
                if (
                    (eff_tok_threshold > 0 and tot_tok >= eff_tok_threshold)
                    or (eff_ctx_threshold > 0 and live_context_window >= eff_ctx_threshold)
                ):
                    context_overflow_detected = True
                err_lines.append(
                    f"\n⚠️ **可能原因：會話上下文過載 (Context Saturation)**\n"
                    f"• 當前會話累積：`{tot_tok:,}` tokens (輸入 `{in_tok:,}` / 共 `{turns}` 輪)\n"
                    f"• 當歷史對話與終端輸出累積過長時，容易觸發模型上下文上限、單次步驟預算超限或語法解析異常。\n\n"
                    f"💡 **建議解法：**\n"
                    f"1. 輸入 `/compact` — 自動將歷史上下文提煉壓縮並無縫開啟新會話（保留進度與決策）\n"
                    f"2. 輸入 `/reset` — 直接重置會話記憶開啟全新對話"
                )
            
            if err_detail:
                err_lines.append(f"\n🔍 **錯誤詳情：**\n```\n{err_detail[:800]}\n```")
            elif tot_tok <= 150000:
                err_lines.append(
                    "\n⚠️ 核心進程未返回詳細標準錯誤輸出，可能因後端 API 請求中斷或終端指令解析異常。\n"
                    "💡 提示：可嘗試使用 `/reset` 開啟新對話，或發送簡短指令重試。"
                )
                
            response_text = "\n".join(err_lines)
        else:
            response_text = "（Agent 回覆為空）"

    if turn_meta is not None:
        final_sess_tok = max(
            user_session_usage.get(user_id, {}).get("total_tokens", 0),
            user_agy_cumulative.get(user_id, {}).get("total_tokens", 0),
            live_session_tokens,
        )
        turn_meta.update({
            "mid_turn_compact": False,
            "context_overflow": context_overflow_detected,
            "live_session_tokens": final_sess_tok,
            "live_context_window": live_context_window,
            "yield_reason": yield_reason,
            "conv_id": target_conv_id,
            "error_detail": err_detail,
        })

    # Background memory extraction and continuous auto-learning from the completed turn.
    # Always feed the clean raw user message (never the auto-compaction handoff wrapper)
    # so injected summary rules/constraints never false-trigger auto-learning or bloat transcripts.
    if not internal_call and response_text and not response_text.startswith(("❌", "⏳")):
        _reset_agy_rate_limit()
        clean_user_prompt = raw_user_prompt if raw_user_prompt is not None else prompt
        try:
            asyncio.create_task(asyncio.to_thread(monitor_and_extract, clean_user_prompt, response_text))
            from learner import auto_learn_from_turn
            auto_learn_from_turn(user_id, clean_user_prompt, response_text, notify_callback=on_learn_notify)
        except Exception as e:
            logger.error("Memory extraction or auto-learning not scheduled for this turn: %s: %s",
                         type(e).__name__, e)
        # Record into the rolling cross-backend transcript for handoff
        append_transcript(user_id, "user", "agy", clean_user_prompt)
        append_transcript(user_id, "assistant", "agy", response_text)

    return response_text, new_conv_id, turn_usage


def _get_current_session_tokens(user_id: int) -> int:
    """Return the highest known cumulative token count for the active session."""
    return max(
        int(user_session_usage.get(user_id, {}).get("total_tokens", 0) or 0),
        int(user_agy_cumulative.get(user_id, {}).get("total_tokens", 0) or 0),
    )


def _merge_usage(acc: Optional[dict], delta: Optional[dict]) -> Optional[dict]:
    """Accumulate turn_usage dicts across auto-compaction continuation segments."""
    if not delta:
        return acc
    if acc is None:
        return dict(delta)
    return {
        "input_tokens": acc.get("input_tokens", 0) + delta.get("input_tokens", 0),
        "output_tokens": acc.get("output_tokens", 0) + delta.get("output_tokens", 0),
        "thinking_tokens": acc.get("thinking_tokens", 0) + delta.get("thinking_tokens", 0),
        "cache_read_tokens": acc.get("cache_read_tokens", 0) + delta.get("cache_read_tokens", 0),
        "total_tokens": acc.get("total_tokens", 0) + delta.get("total_tokens", 0),
        "duration_seconds": acc.get("duration_seconds", 0.0) + delta.get("duration_seconds", 0.0),
    }


def _build_resumed_task_prompt(
    summary_text: str,
    original_prompt: str,
    *,
    is_mid_turn: bool,
    continuation_num: int = 1,
    reason: str = "",
) -> str:
    """Construct the seamless handoff + work continuation prompt for a freshly compacted session."""
    if is_mid_turn:
        reason_label = (
            "上下文超出模型上限，系統已自動應急壓縮救援"
            if reason == "context_overflow"
            else "會話累積 Token 突破自動壓縮門檻，系統已於工具安全點自動壓縮並開啟全新會話"
        )
        return (
            f"【自動上下文壓縮與無縫續做交接（第 {continuation_num} 次）】\n"
            f"原因：{reason_label}。\n"
            "以下是壓縮前保留的完整項目狀態、已完成的決策與斷點前剛執行的步驟紀錄：\n\n"
            f"{summary_text}\n\n"
            "---\n"
            "【使用者原始任務（必須 100% 完成）】\n"
            f"{original_prompt}\n\n"
            "---\n"
            "【強制續做指示】\n"
            "1. 請直接承接上述進度斷點，**繼續執行尚未完成的工作步驟**，直到原始任務的全部要求實質落地並驗證通過。\n"
            "2. 已在磁碟完成且無誤的檔案修改或指令請勿無謂重做；若需確認現狀請直接檢查實際檔案或 git status。\n"
            "3. 嚴禁停下詢問「是否要繼續」或只輸出計畫；請立即自主調用工具執行到底並交付完整結果。"
        )
    return (
        "【前續會話自動壓縮記憶注入】\n"
        "上一會話累積 Token 已達自動壓縮門檻，系統已自動為你提煉核心記憶並開啟清爽的新會話。"
        "請以下方摘要作為背景上下文，直接完成本次使用者的新請求：\n\n"
        f"{summary_text}\n\n"
        "---\n"
        "【本次使用者請求】\n"
        f"{original_prompt}"
    )


async def run_agent_turn(
    prompt: str,
    user_id: int,
    on_progress: Optional[Callable[[str], Coroutine]] = None,
    on_learn_notify: Optional[Callable[[str], Coroutine]] = None,
    *,
    auto_compact: Optional[bool] = None,
) -> Tuple[str, Optional[str], Optional[dict]]:
    """
    Execute a turn, routing to agy or local OpenCode by the user's model.

    Automatically compresses context and seamlessly resumes work when:
    1. Pre-turn: active session already reached AUTO_COMPACT_THRESHOLD (>= 1,000,000 tokens).
    2. Mid-turn: live streamed per-step tokens cross AUTO_COMPACT_THRESHOLD (or single-step
       context window nears hard limit) — gracefully yields at a tool-safe boundary,
       extracts checkpoint memory, opens a fresh session, and immediately resumes the task.
    3. Reactive rescue: the backend fails with a context length/window overflow error —
       extracts disk checkpoint state, opens a fresh session, and automatically finishes the task.

    Returns:
        (response_text, new_conversation_id, turn_usage)
    """
    model = get_user_model(user_id)
    compact_enabled = AUTO_COMPACT_ENABLED if auto_compact is None else bool(auto_compact)
    original_prompt = prompt
    current_prompt = prompt
    compaction_events: List[dict] = []
    accumulated_usage: Optional[dict] = None

    _active_turn_users.add(user_id)
    try:
        # ── OpenCode backend path ──────────────────────────────────────────
        if is_opencode_model(model):
            from opencode_runner import run_opencode_turn
            _last_backend[user_id] = "opencode"

            # Pre-turn auto-compact if existing session already exceeded threshold
            if (
                compact_enabled
                and AUTO_COMPACT_THRESHOLD > 0
                and (get_user_oc_session(user_id) or get_user_conversation(user_id))
                and _get_current_session_tokens(user_id) >= AUTO_COMPACT_THRESHOLD
            ):
                pre_tok = _get_current_session_tokens(user_id)
                if on_progress:
                    try:
                        await on_progress(
                            f"📦 會話已達 {pre_tok:,} tokens（超過 {AUTO_COMPACT_THRESHOLD:,}），正在自動壓縮並接續任務..."
                        )
                    except Exception:
                        pass
                ok, summary_text, old_tok, _ = await compact_user_conversation(
                    user_id=user_id,
                    on_progress=on_progress,
                    seed_fresh_session=False,
                    original_prompt=original_prompt,
                )
                if user_id in _cancelled_users:
                    _cancelled_users.discard(user_id)
                    raise asyncio.CancelledError()
                if ok and summary_text:
                    compaction_events.append({
                        "phase": "pre_turn",
                        "reason": "session_tokens",
                        "old_tokens": old_tok,
                    })
                    current_prompt = _build_resumed_task_prompt(
                        summary_text,
                        original_prompt,
                        is_mid_turn=False,
                    )
                    if on_progress:
                        try:
                            await on_progress(
                                f"🔄 自動壓縮完成（{old_tok:,} → 新會話），正在立即執行任務..."
                            )
                        except Exception:
                            pass

            reply_text, new_sess_id, turn_usage = await run_opencode_turn(
                prompt=current_prompt,
                user_id=user_id,
                model=model,
                on_progress=on_progress,
                on_learn_notify=on_learn_notify,
                raw_user_prompt=original_prompt,
            )
            if compaction_events and isinstance(turn_usage, dict):
                turn_usage = dict(turn_usage)
                turn_usage["auto_compactions"] = compaction_events
            return reply_text, new_sess_id, turn_usage

        # ── Antigravity (agy) backend path with full auto-compact & resume ─
        _last_backend[user_id] = "agy"

        # Step 0: Pre-turn threshold check
        if (
            compact_enabled
            and AUTO_COMPACT_THRESHOLD > 0
            and (get_user_conversation(user_id) or get_user_oc_session(user_id))
            and _get_current_session_tokens(user_id) >= AUTO_COMPACT_THRESHOLD
        ):
            pre_tok = _get_current_session_tokens(user_id)
            logger.info(
                "Pre-turn auto-compact triggered for user %s (%d >= %d)",
                user_id, pre_tok, AUTO_COMPACT_THRESHOLD,
            )
            if on_progress:
                try:
                    await on_progress(
                        f"📦 會話已達 {pre_tok:,} tokens（超過 {AUTO_COMPACT_THRESHOLD:,}），正在自動壓縮記憶並接續任務..."
                    )
                except Exception:
                    pass
            ok, summary_text, old_tok, _ = await compact_user_conversation(
                user_id=user_id,
                on_progress=on_progress,
                seed_fresh_session=False,
                original_prompt=original_prompt,
            )
            if user_id in _cancelled_users:
                _cancelled_users.discard(user_id)
                raise asyncio.CancelledError()
            if ok and summary_text:
                compaction_events.append({
                    "phase": "pre_turn",
                    "reason": "session_tokens",
                    "old_tokens": old_tok,
                })
                current_prompt = _build_resumed_task_prompt(
                    summary_text,
                    original_prompt,
                    is_mid_turn=False,
                )
                if on_progress:
                    try:
                        await on_progress(
                            f"🔄 自動壓縮完成（{old_tok:,} → 新會話），立即接續處理請求..."
                        )
                    except Exception:
                        pass

        # Step 1: Execution + mid-turn / overflow auto-compaction continuation loop
        continuation_count = 0
        reply_text = ""
        new_conv_id: Optional[str] = None

        while True:
            if user_id in _cancelled_users:
                _cancelled_users.discard(user_id)
                raise asyncio.CancelledError()

            turn_meta: dict = {}
            can_continue = compact_enabled and (continuation_count < AUTO_COMPACT_MAX_CONTINUATIONS)

            try:
                reply_text, new_conv_id, turn_usage = await _run_agy_turn(
                    prompt=current_prompt,
                    user_id=user_id,
                    on_progress=on_progress,
                    on_learn_notify=on_learn_notify,
                    allow_mid_turn_yield=can_continue,
                    auto_compact_threshold=AUTO_COMPACT_THRESHOLD,
                    context_window_threshold=AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD,
                    turn_meta=turn_meta,
                    raw_user_prompt=original_prompt,
                )
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.exception("agy turn raised for user %s: %s", user_id, e)
                raise

            accumulated_usage = _merge_usage(accumulated_usage, turn_usage)

            # Determine if mid-turn threshold yield or reactive context overflow occurred
            mid_turn = bool(turn_meta.get("mid_turn_compact"))
            ctx_overflow = bool(turn_meta.get("context_overflow"))

            if (mid_turn or ctx_overflow) and can_continue:
                continuation_count += 1
                trigger_reason = "context_overflow" if ctx_overflow else (turn_meta.get("yield_reason") or "session_tokens")
                peak_tokens = max(
                    int(turn_meta.get("live_session_tokens", 0) or 0),
                    _get_current_session_tokens(user_id),
                )
                live_ctx = int(turn_meta.get("live_context_window", 0) or 0)
                active_cid = turn_meta.get("conv_id") or new_conv_id or get_user_conversation(user_id)

                # Skip live model summary if old session already overflowed or context window
                # is dangerously close to hard limit — disk transcript extraction is instant & lossless.
                skip_live = ctx_overflow or (
                    AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD > 0
                    and live_ctx >= int(AUTO_COMPACT_CONTEXT_WINDOW_THRESHOLD * 0.85)
                )

                logger.info(
                    "Auto-compact continuation #%d for user %s (reason=%s, peak=%d, live_ctx=%d, skip_live=%s)",
                    continuation_count, user_id, trigger_reason, peak_tokens, live_ctx, skip_live,
                )
                if on_progress:
                    try:
                        banner = (
                            f"⚠️ 偵測到上下文上限溢出，啟動第 {continuation_count} 次自動壓縮救援並接回工作..."
                            if ctx_overflow
                            else f"📦 會話已達 {peak_tokens:,} tokens，啟動第 {continuation_count} 次自動壓縮並無縫接回工作..."
                        )
                        await on_progress(banner)
                    except Exception:
                        pass

                ok, summary_text, old_tok, _ = await compact_user_conversation(
                    user_id=user_id,
                    on_progress=on_progress,
                    seed_fresh_session=False,
                    skip_live_summary=skip_live,
                    original_prompt=original_prompt,
                    override_conv_id=active_cid,
                )

                if user_id in _cancelled_users:
                    _cancelled_users.discard(user_id)
                    raise asyncio.CancelledError()

                if ok and summary_text:
                    compaction_events.append({
                        "phase": "overflow_rescue" if ctx_overflow else "mid_turn",
                        "reason": trigger_reason,
                        "old_tokens": max(old_tok, peak_tokens),
                        "continuation": continuation_count,
                    })
                    current_prompt = _build_resumed_task_prompt(
                        summary_text,
                        original_prompt,
                        is_mid_turn=True,
                        continuation_num=continuation_count,
                        reason=trigger_reason,
                    )
                    if on_progress:
                        try:
                            await on_progress(
                                f"🔄 第 {continuation_count} 次自動壓縮完成（{max(old_tok, peak_tokens):,} → 新會話），正在自動接回未完成工作..."
                            )
                        except Exception:
                            pass
                    continue

                logger.warning(
                    "Auto-compact continuation #%d failed for user %s: %s",
                    continuation_count, user_id, (summary_text or "")[:200],
                )
                if mid_turn and not reply_text:
                    reply_text = (
                        f"⚠️ 任務執行至 `{peak_tokens:,}` tokens 觸發自動壓縮，但提煉摘要時發生異常：\n"
                        f"{summary_text}\n\n"
                        "💡 請輸入 `/compact` 或直接回覆「繼續」以接續任務。"
                    )
                break

            # Safety fallback if mid_turn somehow occurred at continuation ceiling
            if mid_turn and not reply_text:
                reply_text = (
                    f"⚠️ 本任務已連續自動壓縮續做達上限（{AUTO_COMPACT_MAX_CONTINUATIONS} 次），"
                    "為避免無窮循環已暫時安全停駐並保留所有檔案與進度。\n"
                    "💡 請檢查目前產出並回覆「繼續」即可開啟下一輪自動續做。"
                )
            break

        if compaction_events:
            if accumulated_usage is None:
                accumulated_usage = {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "thinking_tokens": 0,
                    "cache_read_tokens": 0,
                    "total_tokens": 0,
                    "duration_seconds": 0.0,
                }
            accumulated_usage = dict(accumulated_usage)
            accumulated_usage["auto_compactions"] = compaction_events
            user_last_turn_usage[user_id] = accumulated_usage

        return reply_text, new_conv_id, accumulated_usage
    finally:
        _active_turn_users.discard(user_id)


async def compact_user_conversation(
    user_id: int,
    on_progress: Optional[Callable[[str], Coroutine]] = None,
    *,
    seed_fresh_session: bool = True,
    skip_live_summary: bool = False,
    original_prompt: Optional[str] = None,
    override_conv_id: Optional[str] = None,
) -> Tuple[bool, str, int, int]:
    """
    Compress active conversation context into a structured summary
    and seamlessly reset/seed a fresh conversation session.

    Cross-backend aware: the summary is generated on the backend that
    actually holds the session (which may be the OTHER backend after a
    model switch), then the fresh session is seeded on the CURRENT backend
    — so /compact also migrates memory across backends.

    When seed_fresh_session=False (used by automatic mid-turn / pre-turn
    continuation), skips the extra confirmation seed turn because the caller
    immediately injects the summary + task into the fresh session's first turn.

    Returns:
        (success, message/summary, old_total_tokens, new_total_tokens)
    """
    oc_mode = is_opencode_model(get_user_model(user_id))
    agy_conv = override_conv_id or get_user_conversation(user_id)
    oc_sess = get_user_oc_session(user_id)

    # Pick the backend that actually holds memory as the summary source.
    if oc_mode:
        source = "opencode" if oc_sess else ("agy" if agy_conv else None)
    else:
        source = "agy" if agy_conv else ("opencode" if oc_sess else None)

    if source is None:
        return False, "目前尚未建立任何會話記憶，無需壓縮。", 0, 0

    oc_model_arg = get_user_model(user_id) if oc_mode else None

    old_session = user_session_usage.get(user_id, {})
    old_tokens = max(
        old_session.get("total_tokens", 0),
        user_agy_cumulative.get(user_id, {}).get("total_tokens", 0),
    )

    source_label = "本地 OpenCode" if source == "opencode" else "Antigravity"

    # 1. Generate summary from SOURCE backend (or directly from disk when overflowed)
    summary_reply: Optional[str] = None

    if skip_live_summary:
        if on_progress:
            try:
                await on_progress("💾 正在從本機工作軌跡與狀態快照精準提煉斷點記憶...")
            except Exception:
                pass
        summary_reply = _extract_emergency_summary_from_disk(
            user_id, agy_conv or oc_sess, original_prompt=original_prompt
        )
    else:
        if on_progress:
            try:
                await on_progress(f"🧠 正在從 {source_label} 會話分析與提煉核心記憶...")
            except Exception:
                pass

        task_focus_hint = ""
        if original_prompt:
            task_focus_hint = (
                f"\n特別要求：當前正在執行/即將接續的任務如下，請務必精確列出已完成的步驟、修改過的檔案路徑與尚未完成的剩餘步驟：\n"
                f"「{original_prompt[:600]}」\n"
            )

        summary_prompt = (
            "【系統指令：請為當前會話生成結構化壓縮記憶 (Context Summary)】\n"
            "請對本會話的所有歷史交互、已完成的任務與代碼變更、關鍵架構與技術決策、當前系統運行狀態，以及後續待辦事項，進行高密度、條理清晰的繁體中文總結。\n"
            f"{task_focus_hint}"
            "請按以下結構輸出：\n"
            "### 📋 項目與對話背景\n"
            "### ✅ 已完成事項與關鍵決策\n"
            "### 🔍 當前系統/服務/檔案狀態\n"
            "### 🎯 後續待辦與下一步規劃\n"
            "請直接輸出總結內容，勿帶客套話。"
        )

        if source == "opencode":
            from opencode_runner import run_opencode_turn
            from ui_components import OPENCODE_MODELS

            candidates: List[str] = []
            for cand in [oc_model_arg or get_user_oc_model(user_id), OPENCODE_DEFAULT_MODEL] + [
                m["id"] for m in OPENCODE_MODELS
            ]:
                if cand and cand not in candidates:
                    candidates.append(cand)

            last_error = ""
            for cand in candidates:
                if on_progress:
                    try:
                        await on_progress(f"🧠 正在從 本地 OpenCode 會話提煉記憶（模型: {cand}）...")
                    except Exception:
                        pass
                reply, _, _ = await run_opencode_turn(
                    prompt=summary_prompt,
                    user_id=user_id,
                    model=cand,
                    on_progress=on_progress,
                    internal_call=True,
                )
                if reply and not reply.startswith("❌"):
                    summary_reply = reply
                    break
                last_error = reply or ""
                logger.warning("compact summary failed with OC model %s: %s", cand, last_error[:200])
            if not summary_reply:
                summary_reply = last_error
        else:
            try:
                summary_reply, _, _ = await _run_agy_turn(
                    prompt=summary_prompt,
                    user_id=user_id,
                    on_progress=on_progress,
                    internal_call=True,
                    allow_mid_turn_yield=False,
                    timeout_override=180,
                )
            except asyncio.TimeoutError:
                logger.warning("Live agy summary timed out for user %s; falling back to disk", user_id)
                summary_reply = "❌ 在線提煉超時"

    if not summary_reply or summary_reply.startswith(("❌", "⏳")):
        logger.warning("Live summary turn failed for user %s; attempting disk emergency extraction", user_id)
        fallback_summary = _extract_emergency_summary_from_disk(
            user_id, agy_conv or oc_sess, original_prompt=original_prompt
        )
        if fallback_summary:
            summary_reply = fallback_summary
            if on_progress:
                try:
                    await on_progress("⚠️ 在線提煉受限，已自動透過磁碟工作軌跡精準提煉記憶...")
                except Exception:
                    pass
        else:
            return False, f"提煉對話記憶失敗：\n{summary_reply}", old_tokens, 0

    # Enrich live summary with concrete disk action trail if original_prompt was active
    # (guards against live summary omitting recent mid-turn tool edits).
    if not skip_live_summary and original_prompt and agy_conv:
        ws = _extract_transcript_work_state(agy_conv)
        if ws["completed_actions"] and "本輪斷點前已執行的工具操作" not in summary_reply:
            recent_act = "\n".join(f"- {a}" for a in ws["completed_actions"][-15:])
            summary_reply = (
                f"{summary_reply}\n\n"
                f"### 🔧 斷點前近期執行紀錄（磁碟驗證）\n{recent_act}"
            )

    # Capture peak usage after summary turn completes
    current_session = user_session_usage.get(user_id, {})
    old_tokens = max(
        old_tokens,
        current_session.get("total_tokens", 0),
        user_agy_cumulative.get(user_id, {}).get("total_tokens", 0),
    )

    # 2. Reset BOTH backends' sessions and cumulative baseline — all memory
    # now migrates into the freshly seeded/resumed session on the current backend.
    reset_user_conversation(user_id)
    reset_user_oc_session(user_id)
    clear_agy_cumulative(user_id)
    clear_transcript(user_id)

    # Persist the session summary to SESSIONS.md immediately (crash-safe even before new turn)
    try:
        add_session_summary(summary_reply)
    except Exception:
        pass

    if not seed_fresh_session:
        return True, summary_reply, old_tokens, 0

    if on_progress:
        try:
            await on_progress("🔄 正在注入壓縮記憶至全新會話...")
        except Exception:
            pass

    # 3. Seed new session on the CURRENT backend with the compact summary
    seed_prompt = (
        "【前續會話壓縮記憶注入】\n"
        "以下是上一會話壓縮後的項目狀態與決策摘要，請作為新會話的背景知識承接後續工作：\n\n"
        f"{summary_reply}\n\n"
        "請確認已載入該上下文，並簡短回覆「✅ 已成功載入前續記憶與項目狀態，請指示下一步工作。」"
    )

    if oc_mode:
        from opencode_runner import run_opencode_turn
        seed_reply, new_conv_id, new_turn_usage = await run_opencode_turn(
            prompt=seed_prompt,
            user_id=user_id,
            model=oc_model_arg,
            on_progress=on_progress,
            internal_call=True,
        )
    else:
        seed_reply, new_conv_id, new_turn_usage = await _run_agy_turn(
            prompt=seed_prompt,
            user_id=user_id,
            on_progress=on_progress,
            internal_call=True,
            allow_mid_turn_yield=False,
        )

    new_session = user_session_usage.get(user_id, {})
    new_tokens = new_session.get("total_tokens", 0)
    if new_tokens == 0 and new_turn_usage:
        new_tokens = new_turn_usage.get("total_tokens", 0)

    # The seeded session is now the single source of truth; drop the rolling
    # transcript so no stale handoff context gets injected later.
    clear_transcript(user_id)

    return True, summary_reply, old_tokens, new_tokens

