"""Safe Markdown-to-Telegram-HTML formatting & chunking utilities.

Key guarantees (from Sim 4B/4C & review):
- Never raw-slices compiled HTML (prevents mid-tag / mid-entity HTTP 400 parse errors).
- Converts headings, **bold**, *italic*, bullets, `code`, code blocks, and [text](url)
  (including URLs containing parentheses).
- Avoids cross-paragraph **bold** misnesting.
- Hides `thought chunks` label when 0 and shows `<blockquote expandable>` only when thoughts exist.
"""
import html
import re


def strip_html_tags(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _save_link(match: re.Match, links: list[tuple[str, str]]) -> str:
    idx = len(links)
    links.append((match.group(1), match.group(2)))
    return f"\x00LINK{idx}\x00"


def markdown_to_telegram_html(text: str) -> str:
    """Convert LLM Markdown to safe Telegram HTML without breaking entities or tags."""
    if not text:
        return ""

    code_tokens: list[str] = []
    link_tokens: list[tuple[str, str]] = []

    def save_code(match: re.Match, tag: str) -> str:
        idx = len(code_tokens)
        inner = html.escape(match.group(1))
        code_tokens.append(f"<{tag}>{inner}</{tag}>")
        return f"\x00CODE{idx}\x00"

    # 1. Preserve fenced & inline code before escaping
    out = re.sub(r"```(?:\w+\n)?(.*?)```", lambda m: save_code(m, "pre"), text, flags=re.DOTALL)
    out = re.sub(r"`([^`\n]+)`", lambda m: save_code(m, "code"), out)

    # 2. Preserve markdown links (allow balanced single parentheses inside URLs)
    out = re.sub(
        r"\[([^\]]+)\]\((https?://(?:[^\s\(\)]|\([^\s\(\)]*\))+)\)",
        lambda m: _save_link(m, link_tokens),
        out,
    )

    # 3. Escape HTML entities
    out = html.escape(out)

    # 4. Headings: ### Title -> <b>Title</b>
    out = re.sub(r"^#{1,6}\s+(.+)$", r"<b>\1</b>", out, flags=re.MULTILINE)

    # 5. Bold (**text** / __text__) within a single line/paragraph (no cross-paragraph capture)
    out = re.sub(r"\*\*([^\n]+?)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"__([^\n]+?)__", r"<b>\1</b>", out)

    # 6. Bullets before italic regex so "* item" isn't confused with "*italic*"
    out = re.sub(r"^[ \t]*[\*\-][ \t]+", "• ", out, flags=re.MULTILINE)

    # 7. Italic (*text*) within a single line
    out = re.sub(r"(?<!\*)\*([^\*\n]+?)\*(?!\*)", r"<i>\1</i>", out)

    # 8. Restore links safely
    for idx, (label, url) in enumerate(link_tokens):
        safe_label = html.escape(label)
        safe_url = html.escape(url, quote=True)
        out = out.replace(f"\x00LINK{idx}\x00", f'<a href="{safe_url}">{safe_label}</a>')

    # 9. Restore code blocks
    for idx, token in enumerate(code_tokens):
        out = out.replace(f"\x00CODE{idx}\x00", token)

    # 10. Clean up excessive blank lines while keeping card breathing room
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def split_markdown_chunks(text: str, max_chars: int = 3400) -> list[str]:
    """Split raw Markdown on paragraph/line boundaries BEFORE HTML conversion."""
    cleaned = (text or "").strip()
    if len(cleaned) <= max_chars:
        return [cleaned] if cleaned else []

    chunks: list[str] = []
    current = ""
    for para in cleaned.split("\n\n"):
        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(para) <= max_chars:
            current = para
        else:
            # Split oversized paragraph by line, then hard slice as last resort
            for line in para.splitlines():
                line_cand = f"{current}\n{line}" if current else line
                if len(line_cand) <= max_chars:
                    current = line_cand
                else:
                    if current:
                        chunks.append(current)
                    while len(line) > max_chars:
                        chunks.append(line[:max_chars])
                        line = line[max_chars:]
                    current = line
    if current:
        chunks.append(current)
    return chunks


def render_trace_html(
    *,
    status: str,
    thoughts: str,
    action_lines: list[str],
    thought_chunks: int = 0,
) -> str:
    """Render live Agent Trace message safely under Telegram's 4,096-char limit."""
    meta = html.escape(status)
    if thought_chunks > 0:
        meta += f" • {thought_chunks} thought chunk{'s' if thought_chunks != 1 else ''}"

    parts = [f"<b>🧠 Agent Trace</b> <i>• {meta}</i>"]

    raw_thought = (thoughts or "").strip()
    if raw_thought:
        # Truncate RAW text BEFORE html.escape so tags/entities are never broken
        snippet = raw_thought[-900:]
        if len(raw_thought) > 900:
            snippet = "…" + snippet
        parts.append(f"<blockquote expandable>{html.escape(snippet)}</blockquote>")

    if action_lines:
        parts.append("\n<b>🔧 Actions:</b>")
        # Keep most recent lines if trace grows very long
        shown = action_lines[-14:]
        if len(action_lines) > 14:
            parts.append(f"<i>… ({len(action_lines) - 14} earlier actions in log file)</i>")
        parts.extend(shown)

    return "\n".join(parts)
