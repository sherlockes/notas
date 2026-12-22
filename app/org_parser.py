import re
import html
import unicodedata
from typing import Dict, Any, List, Tuple, Optional


def parse_tags(raw_tags: str) -> List[str]:
    """Parse org tags formatted like ':tag1:tag2:' or 'tag1 tag2'"""
    if not raw_tags:
        return []
    raw = raw_tags.strip()
    if raw.startswith(":") and raw.endswith(":"):
        tags = [t.strip() for t in raw.split(":") if t.strip()]
    else:
        tags = [t.strip().strip(":") for t in raw.split() if t.strip()]
    return tags


def extract_org_metadata(content: str, filename: str = "") -> Dict[str, Any]:
    """Extract ID from properties drawer, title, date, and tags."""
    note_id = None
    title = None
    date = None
    filetags: List[str] = []

    # 1. Properties drawer for ID
    prop_match = re.search(r":PROPERTIES:\s*\n(.*?)\n:END:", content, re.DOTALL | re.IGNORECASE)
    if prop_match:
        drawer_content = prop_match.group(1)
        id_match = re.search(r"^\s*:ID:\s*([^\s\n]+)", drawer_content, re.MULTILINE | re.IGNORECASE)
        if id_match:
            note_id = id_match.group(1).strip()

    # 2. Keywords (#+title, #+date, #+filetags)
    for line in content.splitlines():
        line_clean = line.strip()
        if not line_clean.startswith("#+"):
            continue

        title_m = re.match(r"^#\+(?:title|TITLE):\s*(.*)$", line_clean)
        if title_m and not title:
            title = title_m.group(1).strip()

        date_m = re.match(r"^#\+(?:date|DATE):\s*(.*)$", line_clean)
        if date_m and not date:
            raw_date = date_m.group(1).strip()
            # remove < > if present like <2026-05-06>
            raw_date = re.sub(r"[<>]", "", raw_date).strip()
            date = raw_date

        tags_m = re.match(r"^#\+(?:filetags|FILETAGS|tags|TAGS):\s*(.*)$", line_clean)
        if tags_m:
            filetags.extend(parse_tags(tags_m.group(1)))

    if not title:
        # Fallback to filename without extension
        title = filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ")
        if not title:
            title = "Sin Título"

    return {
        "note_id": note_id,
        "title": title,
        "date": date,
        "filetags": list(dict.fromkeys(filetags))  # unique preserving order
    }


def extract_outgoing_links(content: str) -> List[str]:
    """Extract all target note_ids referenced as [[id:UUID]] in content."""
    matches = re.findall(r"\[\[id:([^\]]+)(?:\]\[([^\]]*))?\]\]", content)
    return list(dict.fromkeys(m[0].strip() for m in matches if m[0].strip()))


def _apply_inline_formatting(out: str) -> str:
    """Apply Org inline text formatting (~code~, *bold*, /italic/, +strike+, _underline_) to escaped HTML."""
    # Verbatim/Code: ~code~ and =code=
    out = re.sub(r'(?<!\w)~([^~\n]+)~(?![\w~])', r'<code>\1</code>', out)
    out = re.sub(r'(?<!\w)=([^=\n]+)=(?![\w=])', r'<code>\1</code>', out)

    # Bold: *bold* (requires boundaries to not break math or bullet points)
    out = re.sub(r'(?<!\w)\*([^*\n]+)\*(?![\w*])', r'<strong>\1</strong>', out)

    # Italic: /italic/
    out = re.sub(r'(?<![a-zA-Z0-9/])\/([^/\n]+)\/(?![a-zA-Z0-9/])', r'<em>\1</em>', out)

    # Strikethrough: +strike+
    out = re.sub(r'(?<!\w)\+([^\+\n]+)\+(?![\w\+])', r'<del>\1</del>', out)

    # Underline: _underline_
    out = re.sub(r'(?<!\w)_([^_\n]+)_(?![\w_])', r'<u>\1</u>', out)

    return out


def _strip_org_links(text: str, id_to_title: Optional[Dict[str, str]] = None) -> str:
    """Replace Org links [[target][label]] or [[target]] with readable text (no HTML <a> tags)."""
    id_map = id_to_title or {}

    def replace_id(match):
        uid = match.group(1).strip()
        label = match.group(2) if match.lastindex and match.lastindex >= 2 and match.group(2) else None
        return label if label else id_map.get(uid, uid)

    def replace_generic(match):
        target = match.group(1)
        label = match.group(2) if match.lastindex and match.lastindex >= 2 and match.group(2) else None
        return label if label else target

    out = re.sub(r'\[\[id:([a-zA-Z0-9_-]+)\]\[(.*?)\]\]', replace_id, text)
    out = re.sub(r'\[\[id:([a-zA-Z0-9_-]+)\]\]', replace_id, out)
    out = re.sub(r'\[\[(?:https?://|file:)([^\]]+)\]\[(.*?)\]\]', replace_generic, out)
    out = re.sub(r'\[\[(?:https?://|file:)([^\]]+)\]\]', replace_generic, out)
    out = re.sub(r'\[\[([^\]]+)\]\[(.*?)\]\]', replace_generic, out)
    out = re.sub(r'\[\[([^\]]+)\]\]', replace_generic, out)
    return out


def _strip_heading_tags(h_text: str) -> Tuple[str, str]:
    """Split inline Org heading tags (e.g. 'Title :tag1:tag2:') from the heading text."""
    tag_match = re.search(r"\s+:([a-zA-Z0-9_@#:]+):\s*$", h_text)
    if not tag_match:
        return h_text, ""
    raw_htags = tag_match.group(1)
    clean_text = h_text[:tag_match.start()]
    tags_html = "".join(
        f' <span class="tag-pill">#{html.escape(t)}</span>'
        for t in raw_htags.split(":")
        if t
    )
    return clean_text, tags_html


def _org_to_plain_text(text: str, id_to_title: Optional[Dict[str, str]] = None) -> str:
    """Convert an Org heading string into plain text suitable for anchor slug generation."""
    rendered = _render_toc_label(text, id_to_title)
    return html.unescape(re.sub(r"<[^>]+>", "", rendered)).strip()


def _render_toc_label(text: str, id_to_title: Optional[Dict[str, str]] = None) -> str:
    """Render heading text for inside a TOC <a> element without nested <a> links."""
    plain_links = _strip_org_links(text, id_to_title)
    return _apply_inline_formatting(html.escape(plain_links))


def _slugify_heading(text: str, used_ids: Dict[str, int]) -> str:
    """Create a unique, URL-safe anchor ID for a heading."""
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    base = f"sec-{slug}" if slug else "sec-section"
    count = used_ids.get(base, 0) + 1
    used_ids[base] = count
    return base if count == 1 else f"{base}-{count}"


def _extract_headings(lines: List[str], id_to_title: Dict[str, str]) -> Tuple[List[Dict[str, Any]], Dict[int, str]]:
    """Collect document headings and assign unique anchor IDs while skipping code/quote/properties blocks."""
    headings: List[Dict[str, Any]] = []
    heading_ids: Dict[int, str] = {}
    used_ids: Dict[str, int] = {}

    in_src = False
    in_quote = False
    in_props = False

    for idx, line in enumerate(lines):
        stripped = line.strip()

        if in_src:
            if re.match(r"^#\+(?:end_src|END_SRC)", stripped, re.IGNORECASE):
                in_src = False
            continue
        if re.match(r"^#\+(?:begin_src|BEGIN_SRC)(?:\s+([a-zA-Z0-9_-]+))?", stripped, re.IGNORECASE):
            in_src = True
            continue

        if in_quote:
            if re.match(r"^#\+(?:end_quote|END_QUOTE)", stripped, re.IGNORECASE):
                in_quote = False
            continue
        if re.match(r"^#\+(?:begin_quote|BEGIN_QUOTE)", stripped, re.IGNORECASE):
            in_quote = True
            continue

        if in_props:
            if re.match(r"^:END:", stripped, re.IGNORECASE):
                in_props = False
            continue
        if re.match(r"^:PROPERTIES:", stripped, re.IGNORECASE):
            in_props = True
            continue

        if stripped == "* --------------------------------------------------":
            continue

        heading_match = re.match(r"^(\*{1,6})\s+(.*)$", stripped)
        if heading_match:
            level = len(heading_match.group(1))
            clean_title, _ = _strip_heading_tags(heading_match.group(2))
            plain = _org_to_plain_text(clean_title, id_to_title)
            anchor_id = _slugify_heading(plain, used_ids)
            label_html = _render_toc_label(clean_title, id_to_title)
            headings.append({
                "line_idx": idx,
                "level": level,
                "id": anchor_id,
                "label_html": label_html,
            })
            heading_ids[idx] = anchor_id

    return headings, heading_ids


def _parse_toc_directive(stripped: str) -> Optional[int]:
    """Parse '#+TOC:' directive. Returns max heading level (0 = suppress, None = not a TOC directive)."""
    if not re.match(r"^#\+toc:", stripped, re.IGNORECASE):
        return None
    if re.match(r"^#\+toc:\s*$", stripped, re.IGNORECASE):
        return 6
    m = re.match(r"^#\+toc:\s+headlines(?:\s+(\d+))?(?:\s+.*)?$", stripped, re.IGNORECASE)
    if m:
        return int(m.group(1)) if m.group(1) is not None else 6
    return 0


def _render_toc_html(headings: List[Dict[str, Any]], max_level: int) -> str:
    """Render an accessible HTML Table of Contents for headings up to max_level."""
    items = [h for h in headings if h["level"] <= max_level]
    if not items:
        return ""

    min_level = min(h["level"] for h in items)
    parts = [
        '<nav class="org-toc" aria-label="Tabla de contenidos">',
        '<div class="org-toc-header"><span class="org-toc-icon">📑</span><span>Tabla de contenidos</span></div>',
        '<ul class="org-toc-list">',
    ]
    for item in items:
        depth = min(item["level"] - min_level, 5)
        parts.append(
            f'<li class="org-toc-item org-toc-depth-{depth}">'
            f'<a href="#{html.escape(item["id"])}">{item["label_html"]}</a>'
            f'</li>'
        )
    parts.append("</ul></nav>")
    return "\n".join(parts)


def render_inline_org(text: str, id_to_title: Optional[Dict[str, str]] = None) -> str:
    """Render inline Org formatting: links, bold, italic, code, etc."""
    id_map = id_to_title or {}

    # Escape raw HTML first to prevent XSS
    out = html.escape(text)

    # 1. Org-roam internal links: [[id:UUID][Label]] or [[id:UUID]]
    def replace_id_link(match):
        uid = match.group(1)
        label = match.group(2) if (len(match.groups()) >= 2 and match.group(2)) else None
        if not label:
            label = id_map.get(uid, uid)
        else:
            label = html.unescape(label)
        label_escaped = html.escape(label)
        return f'<a href="/notes/id/{html.escape(uid)}" class="roam-link" data-id="{html.escape(uid)}"><span class="roam-icon">🔗</span> {label_escaped}</a>'

    out = re.sub(r'\[\[id:([a-zA-Z0-9_-]+)\]\[(.*?)\]\]', replace_id_link, out)
    out = re.sub(r'\[\[id:([a-zA-Z0-9_-]+)\]\]', replace_id_link, out)

    # 2. External links: [[url][Label]] or [[url]]
    def replace_web_link(match):
        url = match.group(1)
        label = match.group(2) if (len(match.groups()) >= 2 and match.group(2)) else url
        label = html.unescape(label)
        return f'<a href="{url}" target="_blank" rel="noopener noreferrer" class="external-link">{html.escape(label)} <span class="ext-icon">↗</span></a>'

    out = re.sub(r'\[\[(https?://[^\]]+)\]\[(.*?)\]\]', replace_web_link, out)
    out = re.sub(r'\[\[(https?://[^\]]+)\]\]', replace_web_link, out)

    # 3. File links: [[file:path][Label]] or [[file:path]]
    def replace_file_link(match):
        fpath = match.group(1)
        label = match.group(2) if (len(match.groups()) >= 2 and match.group(2)) else fpath
        label = html.unescape(label)
        return f'<a href="/notes/{html.escape(fpath)}" class="file-link">📄 {html.escape(label)}</a>'

    out = re.sub(r'\[\[file:([^\]]+)\]\[(.*?)\]\]', replace_file_link, out)
    out = re.sub(r'\[\[file:([^\]]+)\]\]', replace_file_link, out)

    return _apply_inline_formatting(out)


def render_org_to_html(content: str, id_to_title: Optional[Dict[str, str]] = None) -> str:
    """Parses full Org-mode document into structured HTML."""
    id_map = id_to_title or {}
    lines = content.splitlines()
    headings, heading_ids = _extract_headings(lines, id_map)
    html_out: List[str] = []

    in_src_block = False
    src_lang = ""
    src_code: List[str] = []

    in_quote_block = False
    quote_lines: List[str] = []

    in_properties = False
    in_results = False

    in_table = False
    table_rows: List[List[str]] = []

    in_list = False
    list_type = "ul"  # 'ul' or 'ol'

    def close_table():
        nonlocal in_table, table_rows
        if in_table and table_rows:
            html_out.append('<div class="table-responsive"><table class="org-table">')
            first_row = True
            for r in table_rows:
                if len(r) == 1 and r[0] == "---":
                    continue
                html_out.append("<tr>")
                tag = "th" if first_row else "td"
                for cell in r:
                    cell_html = render_inline_org(cell.strip(), id_map)
                    html_out.append(f"<{tag}>{cell_html}</{tag}>")
                html_out.append("</tr>")
                first_row = False
            html_out.append("</table></div>")
            table_rows = []
        in_table = False

    def close_list():
        nonlocal in_list, list_type
        if in_list:
            html_out.append(f"</{list_type}>")
            in_list = False

    for idx, line in enumerate(lines):
        stripped = line.strip()

        # 1. Handle Source Code Blocks (#+BEGIN_SRC ... #+END_SRC)
        src_begin = re.match(r"^#\+(?:begin_src|BEGIN_SRC)(?:\s+([a-zA-Z0-9_-]+))?", stripped, re.IGNORECASE)
        if src_begin:
            close_table()
            close_list()
            in_src_block = True
            src_lang = (src_begin.group(1) or "text").lower()
            src_code = []
            continue

        if in_src_block:
            if re.match(r"^#\+(?:end_src|END_SRC)", stripped, re.IGNORECASE):
                in_src_block = False
                code_text = html.escape("\n".join(src_code))
                html_out.append(
                    f'<div class="code-block-wrapper">'
                    f'<div class="code-header"><span>{src_lang}</span><button class="copy-btn" onclick="navigator.clipboard.writeText(this.parentElement.nextElementSibling.innerText);this.innerText=\'Copiado!\';setTimeout(()=>this.innerText=\'Copiar\',2000)">Copiar</button></div>'
                    f'<pre><code class="language-{src_lang}">{code_text}</code></pre>'
                    f'</div>'
                )
            else:
                src_code.append(line)
            continue

        # 2. Handle Quotes (#+BEGIN_QUOTE ... #+END_QUOTE)
        quote_begin = re.match(r"^#\+(?:begin_quote|BEGIN_QUOTE)", stripped, re.IGNORECASE)
        if quote_begin:
            close_table()
            close_list()
            in_quote_block = True
            quote_lines = []
            continue

        if in_quote_block:
            if re.match(r"^#\+(?:end_quote|END_QUOTE)", stripped, re.IGNORECASE):
                in_quote_block = False
                q_text = "<br>".join([render_inline_org(l, id_map) for l in quote_lines])
                html_out.append(f"<blockquote>{q_text}</blockquote>")
            else:
                quote_lines.append(line)
            continue

        # 3. Handle Properties Drawer (:PROPERTIES: ... :END:)
        if re.match(r"^:PROPERTIES:", stripped, re.IGNORECASE):
            close_table()
            close_list()
            in_properties = True
            continue
        if in_properties:
            if re.match(r"^:END:", stripped, re.IGNORECASE):
                in_properties = False
            continue

        # 4. Handle Results block (#+RESULTS:)
        if re.match(r"^#\+RESULTS:", stripped, re.IGNORECASE):
            close_table()
            close_list()
            in_results = True
            continue

        # 5. Skip org keywords at top (rendered via note metadata banner)
        if stripped.startswith("#+title:") or stripped.startswith("#+TITLE:"):
            continue
        if stripped.startswith("#+date:") or stripped.startswith("#+DATE:"):
            continue
        if stripped.startswith("#+filetags:") or stripped.startswith("#+FILETAGS:"):
            continue
        if stripped.startswith("#+startup:") or stripped.startswith("#+STARTUP:"):
            continue

        # 5b. Table of Contents directive (#+TOC: headlines N)
        toc_max_level = _parse_toc_directive(stripped)
        if toc_max_level is not None:
            close_table()
            close_list()
            if toc_max_level > 0:
                toc_html = _render_toc_html(headings, toc_max_level)
                if toc_html:
                    html_out.append(toc_html)
            continue

        # 6. Horizontal separator
        if re.match(r"^\s*-\s*-{4,}\s*$", stripped) or stripped == "* --------------------------------------------------":
            close_table()
            close_list()
            html_out.append("<hr class='org-hr'>")
            continue

        # 7. Headings (*, **, ***, etc.)
        heading_match = re.match(r"^(\*{1,6})\s+(.*)$", stripped)
        if heading_match:
            close_table()
            close_list()
            level = len(heading_match.group(1))
            h_text, tags_html = _strip_heading_tags(heading_match.group(2))
            rendered_title = render_inline_org(h_text, id_map)
            h_tag = f"h{min(level + 1, 6)}"  # level 1 -> h2 since h1 is note title
            anchor_id = heading_ids.get(idx)
            id_attr = f' id="{html.escape(anchor_id)}"' if anchor_id else ""
            html_out.append(f'<{h_tag}{id_attr} class="org-heading org-h{level}">{rendered_title}{tags_html}</{h_tag}>')
            continue

        # 8. Tables (| col1 | col2 |)
        if stripped.startswith("|") and stripped.endswith("|"):
            close_list()
            cells = [c for c in stripped.split("|")[1:-1]]
            if all(re.match(r"^-+$", c.strip()) for c in cells if c.strip()):
                table_rows.append(["---"])
            else:
                table_rows.append(cells)
            in_table = True
            continue
        else:
            close_table()

        # 9. Lists & Checkboxes
        task_match = re.match(r"^(\s*)[-+*]\s+\[([ Xx-])\]\s+(.*)$", line)
        if task_match:
            if not in_list or list_type != "ul":
                close_list()
                html_out.append('<ul class="org-list org-task-list">')
                in_list = True
                list_type = "ul"
            state = task_match.group(2)
            is_checked = state.upper() == "X"
            chk_attr = "checked" if is_checked else ""
            item_text = render_inline_org(task_match.group(3), id_map)
            status_class = "task-checked" if is_checked else "task-unchecked"
            html_out.append(
                f'<li class="task-item {status_class}">'
                f'<input type="checkbox" disabled {chk_attr}> <span>{item_text}</span>'
                f'</li>'
            )
            continue

        bullet_match = re.match(r"^(\s*)[-+*]\s+(.*)$", line)
        if bullet_match:
            if not in_list or list_type != "ul":
                close_list()
                html_out.append('<ul class="org-list">')
                in_list = True
                list_type = "ul"
            item_text = render_inline_org(bullet_match.group(2), id_map)
            html_out.append(f'<li>{item_text}</li>')
            continue

        num_match = re.match(r"^(\s*)\d+[\.)]\s+(.*)$", line)
        if num_match:
            if not in_list or list_type != "ol":
                close_list()
                html_out.append('<ol class="org-list">')
                in_list = True
                list_type = "ol"
            item_text = render_inline_org(num_match.group(2), id_map)
            html_out.append(f'<li>{item_text}</li>')
            continue

        # Not a list item
        close_list()

        # 10. Empty lines
        if not stripped:
            continue

        # 11. Normal paragraph
        p_html = render_inline_org(stripped, id_map)
        html_out.append(f"<p>{p_html}</p>")

    close_table()
    close_list()

    return "\n".join(html_out)
