"""
Interactive UI Components and Keyboards for Antigravity Telegram Bot.

Provides:
- Paginated Model Selector Inline Keyboard
- Cancellation & Action Buttons
- Status and Help formatting cards
"""

from typing import List, Tuple
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from config import (
    AUTO_COMPACT_ENABLED,
    AUTO_COMPACT_THRESHOLD,
    OPENCODE_DEFAULT_MODEL,
    OPENCODE_TIMEOUT,
    is_opencode_model,
)

# ---------------------------------------------------------------------------
# Supported Models Registry
# ---------------------------------------------------------------------------

AVAILABLE_MODELS: List[dict] = [
    # Gemini 4 Series (Neon, Argon & Hydrogen)
    {"id": "Gemini 4 Neon (XHigh)", "name": "Gemini 4 Neon (XHigh)", "desc": "Neon 極限思考預算，最高推理"},
    {"id": "Gemini 4 Neon (High)", "name": "Gemini 4 Neon (High)", "desc": "Neon 高思考預算，深度推理"},
    {"id": "Gemini 4 Neon (Medium)", "name": "Gemini 4 Neon (Med)", "desc": "Neon 平衡思考預算"},
    {"id": "Gemini 4 Neon (Low)", "name": "Gemini 4 Neon (Low)", "desc": "Neon 低思考預算，極速回覆"},
    {"id": "Orchestrator (Neon)", "name": "Orchestrator (Neon)", "desc": "Neon 編排器"},
    {"id": "Gemini 4 Hydrogen (XHigh)", "name": "Gemini 4 Hydrogen (XHigh)", "desc": "極限思考預算，最高推理"},
    {"id": "Gemini 4 Hydrogen (High)", "name": "Gemini 4 Hydrogen (High)", "desc": "高思考預算，深度推理"},
    {"id": "Gemini 4 Hydrogen (Medium)", "name": "Gemini 4 Hydrogen (Med)", "desc": "平衡思考預算"},
    {"id": "Gemini 4 Hydrogen (Low)", "name": "Gemini 4 Hydrogen (Low)", "desc": "低思考預算，極速回覆"},
    {"id": "Gemini 4 Argon (High)", "name": "Gemini 4 Argon (High)", "desc": "Argon 高思考預算"},
    {"id": "Gemini 4 Argon (Medium)", "name": "Gemini 4 Argon (Med)", "desc": "Argon 平衡思考預算"},
    {"id": "Gemini 4 Argon (Low)", "name": "Gemini 4 Argon (Low)", "desc": "Argon 低思考預算"},
    {"id": "Orchestrator (Argon)", "name": "Orchestrator (Argon)", "desc": "Argon 編排器"},
    # Gemini 3.8 Series
    {"id": "Gemini 3.8 Flash (High)", "name": "Gemini 3.8 Flash (High)", "desc": "高思考預算，深度推理"},
    {"id": "Gemini 3.8 Flash (Medium)", "name": "Gemini 3.8 Flash (Med)", "desc": "平衡思考預算 (預設)"},
    {"id": "Gemini 3.8 Flash (Low)", "name": "Gemini 3.8 Flash (Low)", "desc": "低思考預算，極速回覆"},
    # Claude 5.5 & Other Series
    {"id": "Claude Opus 5.5 (High)", "name": "Claude Opus 5.5 (High)", "desc": "最強架構設計與極限推理"},
    {"id": "Claude Opus 5.5 (Medium)", "name": "Claude Opus 5.5 (Med)", "desc": "Opus 5.5 平衡推理"},
    {"id": "Claude Opus 5.5 (Low)", "name": "Claude Opus 5.5 (Low)", "desc": "Opus 5.5 快速推理"},
    {"id": "Claude Sonnet 5.5 (High)", "name": "Claude Sonnet 5.5 (High)", "desc": "強大程式能力與思考鏈"},
    {"id": "Claude Sonnet 5.5 (Medium)", "name": "Claude Sonnet 5.5 (Med)", "desc": "Sonnet 5.5 平衡推理"},
    {"id": "Claude Sonnet 5.5 (Low)", "name": "Claude Sonnet 5.5 (Low)", "desc": "Sonnet 5.5 快速推理"},
    {"id": "GPT-OSS 120B (Medium)", "name": "GPT-OSS 120B (Med)", "desc": "開放權重大型開源模型"},
]

PAGE_SIZE = 6


# ---------------------------------------------------------------------------
# Local OpenCode Models Registry (curated, verified working)
# ---------------------------------------------------------------------------

OPENCODE_MODELS: List[dict] = [
    # 官方 OpenCode 免費模型
    {"id": "opencode/beam-free", "name": "Beam Free", "desc": "官方免費模型"},
    {"id": "opencode/big-pickle", "name": "Big Pickle", "desc": "官方免費模型"},
    {"id": "opencode/deepseek-v4.1-flash-free", "name": "DeepSeek V4.1 Flash Free", "desc": "官方免費 V4.1 極速版"},
    {"id": "opencode/flint-40b-free", "name": "Flint 40B Free", "desc": "官方免費 40B 大模型"},
    {"id": "opencode/hy4-flash-free", "name": "HY4 Flash Free", "desc": "官方免費 HY4 極速模型"},
    {"id": "opencode/iceman-free", "name": "Iceman Free", "desc": "官方免費模型"},
    {"id": "opencode/inkling-2-small-free", "name": "Inkling 2 Small Free", "desc": "官方免費輕量模型"},
    {"id": "opencode/longcat-2.5-free", "name": "Longcat 2.5 Free", "desc": "官方免費模型"},
    {"id": "opencode/mimo-v2.6-flash-free", "name": "MiMo V2.6 Flash Free", "desc": "官方免費極速模型"},
    {"id": "opencode/nemotron-3.5-super-vl-free", "name": "Nemotron 3.5 Super VL Free", "desc": "官方免費視覺語言大模型"},
    {"id": "opencode/nemotron-3.5-lightning-free", "name": "Nemotron 3.5 Lightning Free", "desc": "官方免費輕量推理模型"},
    {"id": "opencode/tidepool-alpha-free", "name": "Tidepool Alpha Free", "desc": "官方免費 Alpha 模型"},
    # SenseNova 託管模型
    {"id": "sensenova/deepseek-v4-flash", "name": "DeepSeek V4 Flash", "desc": "極速回覆 (預設備援)"},
    {"id": "sensenova/deepseek-flash", "name": "DeepSeek Flash", "desc": "SenseNova DeepSeek 極速版"},
    {"id": "sensenova/deepseek-v4-pro", "name": "DeepSeek V4 Pro", "desc": "較強推理"},
    {"id": "sensenova/sensenova-6.8-flash-lite", "name": "SenseNova 6.8 Flash Lite", "desc": "日日新 6.8 輕量對話"},
    {"id": "sensenova/kimi-k3", "name": "Kimi K3", "desc": "長文本對話"},
    {"id": "sensenova/glm-5.2", "name": "GLM 5.2", "desc": "通用對話"},
    # 其他專用模型
    {"id": "minimax-cn-coding-plan/MiniMax-M3", "name": "MiniMax M3", "desc": "Coding 方案額度"},
    {"id": "minimax-cn-coding-plan/MiniMax-M3.1-Flash", "name": "MiniMax M3.1 Flash", "desc": "Coding 方案極速版"},
]

_AGY_SECTION_TITLE = "⚡ Antigravity 模型"
_OC_SECTION_TITLE = "💻 本地 OpenCode 模型"


def resolve_model_alias(model_query: str) -> str:
    """
    Resolve user input to canonical model ID if possible.
    Supports partial matches and aliases for both Antigravity models
    ('3.8', 'sonnet', ...) and OpenCode models ('deepseek', 'spark',
    'minimax', 'kimi', 'glm', 'ollama', 'provider/model', ...).
    """
    query = model_query.strip()
    if not query:
        return ""

    # Direct case-insensitive match against id or name (both backends)
    for m in AVAILABLE_MODELS + OPENCODE_MODELS:
        if m["id"].lower() == query.lower() or m["name"].lower() == query.lower():
            return m["id"]

    q_clean = query.lower().replace("-", " ").replace("_", " ")

    # Explicit provider/model ids pass through (e.g. sensenova/kimi-k3)
    if "/" in query:
        for m in OPENCODE_MODELS:
            if m["id"].lower() == query.lower().strip():
                return m["id"]
        for m in OPENCODE_MODELS:
            if q_clean in m["id"].lower():
                return m["id"]
        return query.strip()

    # OpenCode provider keywords (checked before agy aliases to avoid collisions)
    if "beam" in q_clean:
        return "opencode/beam-free"

    if "pickle" in q_clean:
        return "opencode/big-pickle"

    if "flint" in q_clean:
        return "opencode/flint-40b-free"

    if "hy4" in q_clean:
        return "opencode/hy4-flash-free"

    if "iceman" in q_clean:
        return "opencode/iceman-free"

    if "inkling" in q_clean:
        return "opencode/inkling-2-small-free"

    if "longcat" in q_clean:
        return "opencode/longcat-2.5-free"

    if "mimo" in q_clean:
        return "opencode/mimo-v2.6-flash-free"

    if "tidepool" in q_clean:
        return "opencode/tidepool-alpha-free"

    if "nemotron" in q_clean:
        if "super" in q_clean or "vl" in q_clean or "ultra" in q_clean:
            return "opencode/nemotron-3.5-super-vl-free"
        return "opencode/nemotron-3.5-lightning-free"

    if "spark" in q_clean or "muse" in q_clean:
        return "opencode/beam-free"

    if "deepseek" in q_clean:
        if "4.1" in q_clean or "v4.1" in q_clean or "free" in q_clean:
            return "opencode/deepseek-v4.1-flash-free"
        if "pro" in q_clean or "v4 pro" in q_clean:
            return "sensenova/deepseek-v4-pro"
        return "sensenova/deepseek-v4-flash"

    if "kimi" in q_clean or q_clean.strip() == "k3":
        return "sensenova/kimi-k3"

    if "glm" in q_clean:
        return "sensenova/glm-5.2"

    if "minimax" in q_clean or "m2" in q_clean or "m3" in q_clean:
        if "3.1" in q_clean or "flash" in q_clean:
            return "minimax-cn-coding-plan/MiniMax-M3.1-Flash"
        return "minimax-cn-coding-plan/MiniMax-M3"

    if "6.8" in q_clean or "68" in q_clean.replace(" ", ""):
        return "sensenova/sensenova-6.8-flash-lite"

    if "cliproxy" in q_clean:
        return "cliproxy/sensenova-fast"

    if "sensenova" in q_clean and "fast" in q_clean:
        return "sensenova/deepseek-v4-flash"

    # Quick aliases for Antigravity model versions
    if "orchestrator" in q_clean:
        if "neon" in q_clean:
            return "Orchestrator (Neon)"
        return "Orchestrator (Argon)"

    if "neon" in q_clean:
        if "xhigh" in q_clean or "x-high" in q_clean:
            return "Gemini 4 Neon (XHigh)"
        if "high" in q_clean:
            return "Gemini 4 Neon (High)"
        if "low" in q_clean:
            return "Gemini 4 Neon (Low)"
        return "Gemini 4 Neon (Medium)"

    if "hydrogen" in q_clean or "gemini 4" in q_clean or q_clean.startswith("4 ") or q_clean == "4":
        if "xhigh" in q_clean or "x-high" in q_clean:
            return "Gemini 4 Hydrogen (XHigh)"
        if "high" in q_clean:
            return "Gemini 4 Hydrogen (High)"
        if "low" in q_clean:
            return "Gemini 4 Hydrogen (Low)"
        return "Gemini 4 Hydrogen (Medium)"

    if "argon" in q_clean:
        if "high" in q_clean:
            return "Gemini 4 Argon (High)"
        if "low" in q_clean:
            return "Gemini 4 Argon (Low)"
        return "Gemini 4 Argon (Medium)"

    if "3.8" in q_clean:
        if "high" in q_clean:
            return "Gemini 3.8 Flash (High)"
        elif "low" in q_clean:
            return "Gemini 3.8 Flash (Low)"
        else:
            return "Gemini 3.8 Flash (Medium)"

    if "opus" in q_clean:
        if "low" in q_clean:
            return "Claude Opus 5.5 (Low)"
        if "med" in q_clean:
            return "Claude Opus 5.5 (Medium)"
        return "Claude Opus 5.5 (High)"

    if "sonnet" in q_clean:
        if "high" in q_clean:
            return "Claude Sonnet 5.5 (High)"
        if "low" in q_clean:
            return "Claude Sonnet 5.5 (Low)"
        return "Claude Sonnet 5.5 (Medium)"

    if "oss" in q_clean or "gpt" in q_clean:
        return "GPT-OSS 120B (Medium)"

    # Substring match in id or name (both backends, agy first)
    for m in AVAILABLE_MODELS + OPENCODE_MODELS:
        if q_clean in m["id"].lower() or q_clean in m["name"].lower():
            return m["id"]

    # Fallback to verbatim query
    return query


def build_model_keyboard(current_model: str, page: int = 0) -> Tuple[InlineKeyboardMarkup, int, int]:
    """
    Build a paginated inline keyboard for unified model selection.
    Sections: Antigravity models first, then local OpenCode models.
    Selecting an OpenCode model switches the backend to local OpenCode;
    agy-model turns auto-fallback to OpenCode when agy fails.
    Returns (keyboard_markup, current_page, total_pages).
    """
    combined: List[Tuple[str, dict]] = (
        [("agy", m) for m in AVAILABLE_MODELS]
        + [("oc", m) for m in OPENCODE_MODELS]
    )
    oc_start_idx = len(AVAILABLE_MODELS)
    total_pages = max(1, (len(combined) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))

    start_idx = page * PAGE_SIZE
    end_idx = min(start_idx + PAGE_SIZE, len(combined))
    page_items = combined[start_idx:end_idx]

    buttons: List[List[InlineKeyboardButton]] = []

    for offset, (section, m) in enumerate(page_items):
        global_idx = start_idx + offset
        # Section header when a section starts on this page
        if global_idx == 0:
            buttons.append([InlineKeyboardButton(f"── {_AGY_SECTION_TITLE} ──", callback_data="noop")])
        elif global_idx == oc_start_idx:
            buttons.append([InlineKeyboardButton(f"── {_OC_SECTION_TITLE} ──", callback_data="noop")])

        model_id = m["id"]
        is_active = (model_id.lower() == (current_model or "").lower())
        prefix = "✓ " if is_active else ""
        suffix = "" if section == "agy" else " (OC)"
        button_text = f"{prefix}{m['name']}{suffix}"
        buttons.append([
            InlineKeyboardButton(
                text=button_text,
                callback_data=f"set_model:{model_id}"
            )
        ])

    # Navigation row
    nav_row: List[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(InlineKeyboardButton("⬅️ 上一頁", callback_data=f"page_model:{page - 1}"))
    
    nav_row.append(InlineKeyboardButton(f"📄 {page + 1}/{total_pages}", callback_data="noop"))
    
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton("下一頁 ➡️", callback_data=f"page_model:{page + 1}"))

    buttons.append(nav_row)

    # Action row (Close)
    buttons.append([
        InlineKeyboardButton("❌ 關閉選單", callback_data="close_model_picker")
    ])

    return InlineKeyboardMarkup(buttons), page, total_pages


def build_cancel_keyboard() -> InlineKeyboardMarkup:
    """Build an inline keyboard with a Cancel button for ongoing tasks."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🛑 中止執行 (Cancel)", callback_data="cancel_task")]
    ])


def format_usage_card(
    user_id: int,
    user_name: str,
    current_model: str,
    conversation_id: str | None,
    usage_summary: dict,
) -> str:
    """Format a rich token & resource usage report card in standard Markdown."""
    session = usage_summary.get("session") or {}
    last_turn = usage_summary.get("last_turn") or {}
    lifetime = usage_summary.get("lifetime") or {}

    conv_display = f"`{conversation_id}`" if conversation_id else "*（無活躍會話）*"

    # Format session stats
    session_turns = session.get("num_turns", 0)
    session_total = session.get("total_tokens", 0)
    session_input = session.get("input_tokens", 0)
    session_output = session.get("output_tokens", 0)
    session_thinking = session.get("thinking_tokens", 0)
    session_cache = session.get("cache_read_tokens", 0)

    # Format last turn stats
    last_total = last_turn.get("total_tokens", 0)
    last_input = last_turn.get("input_tokens", 0)
    last_output = last_turn.get("output_tokens", 0)
    last_thinking = last_turn.get("thinking_tokens", 0)
    last_duration = last_turn.get("duration_seconds", 0.0)

    # Format lifetime stats
    life_turns = lifetime.get("turns", 0)
    life_total = lifetime.get("total_tokens", 0)
    life_input = lifetime.get("input_tokens", 0)
    life_output = lifetime.get("output_tokens", 0)

    lines = [
        "📊 **Antigravity Token 用量與資源統計**\n",
        f"👤 **使用者**: {user_name} (`{user_id}`)",
        f"🧠 **當前模型**: `{current_model}`",
        f"🔌 **後端**: {'💻 本地 OpenCode' if is_opencode_model(current_model) else '⚡ Antigravity'}",
        f"💬 **會話 ID**: {conv_display}\n",
        "🔹 **當前會話用量 (Current Session):**",
    ]

    if session_total > 0:
        lines.extend([
            f"• 會話輪次: `{session_turns}` 輪",
            f"• 總消耗: `{session_total:,}` tokens",
            f"  ├ 📥 提示詞 (Input): `{session_input:,}`",
            f"  ├ 📤 模型輸出 (Output): `{session_output:,}`",
            f"  ├ 🧠 深度思考 (Thinking): `{session_thinking:,}`",
            f"  └ ⚡ 快取命中 (Cache Read): `{session_cache:,}`",
        ])
    else:
        lines.append("• 尚未開始對話或已重置會話記憶")

    if AUTO_COMPACT_ENABLED and AUTO_COMPACT_THRESHOLD > 0:
        pct = min(100.0, (session_total / AUTO_COMPACT_THRESHOLD) * 100.0)
        lines.append(
            f"• 🔄 自動壓縮續做: `已啟用`（門檻 `{AUTO_COMPACT_THRESHOLD:,}` tokens · 目前 `{pct:.1f}%`）"
        )
    else:
        lines.append("• 🔄 自動壓縮續做: `已停用`")

    lines.append("\n🔹 **最近單輪消耗 (Last Turn):**")
    if last_total > 0:
        lines.extend([
            f"• 本輪總計: `{last_total:,}` tokens (耗時 {last_duration:.1f}s)",
            f"  ├ 📥 提示詞: `{last_input:,}`",
            f"  ├ 📤 輸出: `{last_output:,}`",
            f"  └ 🧠 思考: `{last_thinking:,}`",
        ])
    else:
        lines.append("• 尚無最近單輪記錄")

    lines.append("\n🔹 **全域累計統計 (Since Bot Startup):**")
    lines.extend([
        f"• 總請求輪次: `{life_turns}` 輪",
        f"• 累計總消耗: `{life_total:,}` tokens",
    ])
    if life_total > 0:
        lines.extend([
            f"  ├ 📥 提示詞: `{life_input:,}`",
            f"  └ 📤 模型輸出: `{life_output:,}`",
        ])

    lines.append("\n💡 *提示：使用 /reset 可開啟新對話並重置會話計數，每輪對話底部亦會顯示即時用量。*")

    return "\n".join(lines)


def format_status_card(
    user_id: int,
    user_name: str,
    current_model: str,
    conversation_id: str | None,
    uptime_str: str,
    is_running: bool,
    workspace_dir: str,
    proxy_url: str | None = None,
    usage_stats: dict | None = None,
    oc_session_id: str | None = None,
    oc_model: str | None = None,
) -> str:
    """Format a rich status overview in standard Markdown."""
    status_icon = "🟢 正在運行任務..." if is_running else "⚪ 空閒中 (Idle)"
    conv_display = f"`{conversation_id}`" if conversation_id else "*（尚未建立，傳送訊息將開啟）*"
    proxy_display = f"`{proxy_url}`" if proxy_url else "無代理 (Direct Connection)"
    backend_label = "💻 本地 OpenCode" if is_opencode_model(current_model) else "⚡ Antigravity"
    fallback_display = "agy 異常時自動切換 💻 本地 OpenCode 備援"
    oc_sess_display = f"`{oc_session_id}`" if oc_session_id else "（無）"

    session = (usage_stats or {}).get("session") or {}
    total_tokens = session.get("total_tokens", 0)
    turns = session.get("num_turns", 0)

    if total_tokens > 0:
        usage_line = f"📊 **Token 用量**: `{total_tokens:,}` tokens (當前會話 {turns} 輪)\n"
    else:
        usage_line = "📊 **Token 用量**: `0` tokens\n"

    if AUTO_COMPACT_ENABLED and AUTO_COMPACT_THRESHOLD > 0:
        pct = min(100.0, (total_tokens / AUTO_COMPACT_THRESHOLD) * 100.0)
        auto_compact_line = f"📦 **自動壓縮續做**: 超過 `{AUTO_COMPACT_THRESHOLD:,}` tokens 自動壓縮並接回工作 (`{pct:.1f}%`)\n"
    else:
        auto_compact_line = "📦 **自動壓縮續做**: 已停用\n"

    return (
        f"📊 **Antigravity Agent 狀態報告**\n\n"
        f"👤 **使用者**: {user_name} (`{user_id}`)\n"
        f"⚡ **運作狀態**: {status_icon}\n"
        f"🔌 **當前後端**: {backend_label}\n"
        f"🧠 **當前模型**: `{current_model}`\n"
        f"💬 **AGY 會話 ID**: {conv_display}\n"
        f"💻 **OC 會話 ID**: {oc_sess_display}\n"
        f"🔁 **自動備援**: {fallback_display}\n"
        f"{usage_line}"
        f"{auto_compact_line}"
        f"📂 **工作目錄**: `{workspace_dir}`\n"
        f"🌐 **網路代理**: {proxy_display}\n"
        f"⏱️ **Bot 上線時長**: {uptime_str}\n\n"
        f"💡 *提示：使用 /model 切換模型（含 OpenCode 模型），使用 /usage 查看詳細 Token 用量，使用 /reset 重置會話記憶。*"
    )


def format_help_card(current_model: str, timeout_seconds: int) -> str:
    """Format a rich help documentation card in standard Markdown."""
    return (
        "🤖 **Antigravity Telegram Bot 指南**\n\n"
        "你可以透過此 Bot 隨時隨地遠端調度你的 Antigravity AI Agent。\n"
        "Agent 具備完整的程式碼編寫、終端指令執行、文件讀寫與多模態分析能力。\n\n"
        "🎯 **會話與系統控制：**\n"
        "• `/usage` — 📊 查看 Token 用量與資源消耗統計\n"
        "• `/model` — 🧠 點擊按鈕互動式切換 AI 模型（含 💻 本地 OpenCode 模型）\n"
        "• `/memory` — 🧠 查看與管理本機持久記憶 (MEMORY.md / USER.md)\n"
        "• `/compact` — 📦 壓縮當前上下文（瘦身並保留關鍵記憶）\n"
        "• `/reset` 或 `/new` — 🔄 開啟全新對話會話\n"
        "• `/status` — 📈 查看目前 Agent 狀態與會話資訊\n"
        "• `/cancel` — 🛑 中止正在執行的耗時任務\n"
        "• `/clear` — 🧹 清理暫存的多模態快取檔案\n"
        "• `/diff` — 🔍 零 Token 即時檢視工作目錄 Git 代碼變更\n"
        "• `/help` — 📖 顯示此說明卡片\n\n"
        "⚡ **工作流程、推理與自主攻堅：**\n"
        "• `/skills` [名稱] — 🧩 瀏覽與檢視本地或全域技能庫 (Skills)\n"
        "• `/learn` [重點] — 🎓 檢視對話或針對指正提煉硬性規則 (Policies)\n"
        "• `/plan` <需求> — 📋 生成實作方案工件（審閱確認後才動手改代碼）\n"
        "• `/grill-me` <需求> — 🥩 深度面談提問，排查邊界情況與極端情境\n"
        "• `/goal` <目標> — 🎯 持續自主執行、驗證與除錯直到終端目標達成\n"
        "• `/boost` <難題> — 🚀 啟用最高強度深度推理攻克棘手 Bug 或演算法\n"
        "• `/teamwork` <專案> — 👥 調度多 Agent 協同團隊並行推進大規模任務\n"
        "• `/browser` <網址/目標> — 🌐 啟動聯網檢索與網頁內容/UI 渲染驗證\n"
        "• `/btw` <簡短問題> — 💬 背景獨立插問（完全不污染主任務會話記憶）\n"
        "• `/schedule` <時間> <指令> — ⏱️ 設定倒數計時提醒或定時背景任務\n\n"
        "📬 **任務進行中輸入新訊息：**\n"
        "• 新訊息會自動**排入佇列**，待當前任務結束後依序處理，不會浪費 Token\n"
        "• 欲立即修正，請用 `/steer <修正內容>` 中止當前任務後重發\n\n"
        f"⚙️ **目前預設模型：** `{current_model}`\n"
        f"⏳ **單次執行超時：** {timeout_seconds} 秒"
    )

