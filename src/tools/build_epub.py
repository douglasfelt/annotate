import argparse
import html
import json
from pathlib import Path
import re
from typing import List, Literal

from ebooklib import epub

# --- Paths ---
PROJECT_ROOT = Path(__file__).resolve().parents[2]

INPUT_JSONL_NAME = "annotated_book.jsonl"
OUTPUT_EPUB_NAME = "fusheng_liuji_annotated.epub"

INPUT_JSONL = PROJECT_ROOT / "src" / "generated" / INPUT_JSONL_NAME
OUTPUT_EPUB = PROJECT_ROOT / "src" / "generated" / OUTPUT_EPUB_NAME

EINK_CSS = """
body {
    font-family: serif;
    line-height: 1.85;
    margin: 0.6em;
}
h1.chapter-title {
    font-size: 1.4em;
    border-bottom: 1px solid #000;
    padding-bottom: 0.3em;
    margin-top: 1em;
    margin-bottom: 1em;
}
p.en-para {
    position: relative;
    padding-right: 2.5em;
    font-size: 1.05em;
    line-height: 1.65;
    text-indent: 1.5em;
    margin-top: 0;
    margin-bottom: 1em;
}
p.zh-para {
    position: relative;
    padding-right: 2.5em;
    font-family: "Noto Serif CJK TC", "Noto Serif CJK SC", "Source Han Serif TC", "Songti SC", serif;
    font-size: 1.25em;
    text-indent: 2ic;
    text-align: start;
    line-break: anywhere;
    word-break: break-all;
    hanging-punctuation: none;
    font-feature-settings: "halt" 0, "palt" 0, "chws" 0, "vchw" 0;
    margin-top: 0;
    margin-bottom: 1.1em;
}
/* Structural numbering markers */
.para-num, .s-num {
    position: absolute;
    right: 0;
    left: auto;
    font-size: 0.75em;
    color: #666;
    font-weight: normal;
    text-indent: 0;
    white-space: nowrap;
}
.para-num {
    top: 0;
}

a.zh-phrase {
    color: inherit;
    text-decoration: none;
    display: inline;
    word-break: normal;
}
/* Chinese chapters: locked to the 1ic ideographic grid */
a.zh-sent-ref {
    display: inline-block;
    text-align: center;
    text-indent: 0;
    font-size: 1em;
    font-family: inherit;
    white-space: nowrap;
    line-break: normal;
    word-break: normal;
    vertical-align: baseline;
    text-decoration: none;
    color: inherit;
    margin: 0;
}

/* English chapters: standard Western superscript footnote markers */
a.en-sent-ref {
    font-size: 0.72em;
    vertical-align: super;
    text-decoration: none;
    color: inherit;
    margin-left: 1px;
    margin-right: 3px;
}

aside.popup-entry {
    font-size: 0.95em;
    margin-bottom: 0.8em;
    line-height: 1.45;
}
.popup-zh-sentence {
    font-size: 1.3em;
    font-weight: bold;
    line-height: 1.6;
    margin-bottom: 0.45em;
}
.backlink {
    text-decoration: none;
    font-weight: bold;
}
.return-link {
    text-align: right;
    margin-top: 0.5em;
}
.title-page {
    text-align: center;
    margin-top: 25%;
}
.title-page h1 {
    font-size: 2em;
    letter-spacing: 0.15em;
    margin-bottom: 0.4em;
}
.title-page .subtitle {
    font-size: 1.2em;
    margin-bottom: 1.2em;
}
.title-page .author {
    font-size: 1.1em;
}
.source-note {
    font-size: 0.8em;
    font-style: italic;
    margin-top: 2.5em;
}
nav ol li a,
nav a:link,
nav a:visited {
    text-decoration: none !important;
    border-bottom: none !important;
    color: inherit;
}
nav > ol > li > span,
nav > ol > li > a {
    font-weight: bold;
    font-size: 1.2em;
    display: block;
    margin-top: 0.6em;
    margin-bottom: 0.2em;
}
h2.notes-heading {
    page-break-before: always;
    break-before: page;
    font-size: 1.2em;
    margin-top: 0;
    border-bottom: 1px solid #000;
    padding-bottom: 0.3em;
    margin-bottom: 0.8em;
}
aside.popup-entry {
    font-size: 0.95em;
    margin-bottom: 0.85em;
    line-height: 1.5;
}
.note-head-zh {
    font-size: 1.25em;
    font-weight: normal;
}
.note-head-en {
    font-size: 1.0em;
    font-weight: normal;
    margin-bottom: 0.25em;
}
.zh-span-hl, .en-span-hl {
    text-decoration: underline;
    text-underline-offset: 0.16em;
}
.zh-span-sep {
    margin-left: 0.1em;
    margin-left: 0.1ic;
}
.en-span-sep {
    margin-left: 0.15em;
}
.note-head-py {
    font-style: italic;
}
aside.popup-entry ul {
    margin-top: 0.3em;
    margin-bottom: 0.2em;
    padding-left: 1.3em;
}
.en-note {
    font-family: Georgia, "Times New Roman", serif;
}
@keyframes target-highlight {
    0% { background-color: #d0d0d0; }
    100% { background-color: transparent; }
}

/* Target highlighting */
:target {
    /* E-ink friendly defaults: bold text and a left border, which do not rely on animations or grayscale backgrounds */
    font-weight: bold;
    border-left: 4px solid #000;
    padding-left: 0.5em;
    /* Basic animation fallback for devices ignoring media queries */
    animation: target-highlight 4s step-end;
}

/* Progressive enhancement for LCD/OLED screens */
@media (update: fast) {
    :target {
        font-weight: inherit;
        border-left: none;
        padding-left: 0;
        animation: target-highlight 4s ease-out;
    }
}
h2.notes-heading:target {
    font-weight: bold;
    border-left: none;
    padding-left: 0;
    animation: none;
}
ul.en-note > li {
    margin-top: 0.8em;
    margin-bottom: 0.8em;
}
.note-lead {
    display: block;
    margin-bottom: 0.2em;
}
.note-body {
    display: block;
}

"""


HALF_TO_FULL_PUNCT = str.maketrans({
    ",": "，",
    ";": "；",
    ":": "：",
    "?": "？",
    "!": "！",
    "(": "（",
    ")": "）",
})

def normalize_zh_width(text: str) -> str:
    """Converts stray ASCII punctuation in Chinese text to full-width so the character grid stays even."""
    return text.translate(HALF_TO_FULL_PUNCT)


def load_records(jsonl_path: Path) -> tuple[dict, List[dict]]:
    """Returns (metadata_dict, paragraph_records)."""
    metadata = {
        "title_zh": "浮生六記",
        "title_en": "Six Records of a Floating Life",
        "author_zh": "沈復",
        "author_en": "Shen Fu",
        "source_note": "Sourced from the Project Gutenberg eBook",
    }
    records = []
    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("type") == "metadata":
                metadata.update(rec)
            else:
                records.append(rec)
    return metadata, records

def build_title_page_html(metadata: dict) -> str:
    """Renders a clean centered e-ink title page from the JSONL metadata record."""
    title_zh = html.escape(metadata.get("title_zh", ""))
    title_en = html.escape(metadata.get("title_en", ""))
    author_zh = html.escape(metadata.get("author_zh", ""))
    author_en = html.escape(metadata.get("author_en", ""))
    source_note = html.escape(metadata.get("source_note", ""))

    author_line = f"{author_zh} &mdash; {author_en}" if author_zh and author_en else (author_zh or author_en)
    source_html = f'<div class="source-note">{source_note}</div>' if source_note else ""

    return f"""<div class="title-page">
  <h1>{title_zh}</h1>
  <div class="subtitle">{title_en}</div>
  <div class="author">{author_line}</div>
  {source_html}
</div>"""

def group_into_chapters(records: List[dict]) -> tuple[List[dict], List[dict]]:
    """Separates pre-chapter front matter from chapters marked with type 'chapter_title'."""
    front_matter = []
    chapters = []
    current = None

    for rec in records:
        if rec.get("type") == "chapter_title":
            if current is not None and current["records"]:
                chapters.append(current)
            orig = re.sub(r"\s+", " ", rec["original_paragraph"]).strip()
            en_heading = re.sub(
                r"\s+",
                " ",
                " ".join(s["english"] for s in rec["annotation"].get("sentences", [])),
            ).strip()
            current = {
                "zh_title": orig,
                "en_title": en_heading if en_heading else orig,
                "records": [],
            }
        elif current is None:
            front_matter.append(rec)
        else:
            current["records"].append(rec)

    if current is not None and current["records"]:
        chapters.append(current)

    print("Detected chapters:", [c["zh_title"] for c in chapters])
    return front_matter, chapters


def format_notes_list_zh(notes: List[dict]) -> str:
    """Formats Chinese popup notes: <strong>Chinese</strong> <em>(pinyin, English)</em>: note"""
    if not notes:
        return ""
    items = []
    for n in notes:
        term, py, en_gloss, note = html.escape(n["term"]), html.escape(n["pinyin"]), html.escape(n["english_anchor"]), html.escape(n["note"])
        items.append(f"<li><strong>{term}</strong> <em>({py}, {en_gloss})</em>: {note}</li>")
    return '<ul lang="en" class="en-note">' + "".join(items) + "</ul>"


def format_notes_list_en(notes: List[dict]) -> str:
    """Formats English popup notes: <strong>English</strong> <em>(Chinese, pinyin)</em>: note"""
    if not notes:
        return ""
    items = []
    for n in notes:
        term, py, en_gloss, note = html.escape(n["term"]), html.escape(n["pinyin"]), html.escape(n["english_anchor"]), html.escape(n["note"])
        items.append(f"<li><strong>{en_gloss}</strong> <em>({term}, {py})</em>: {note}</li>")
    return '<ul lang="en" class="en-note">' + "".join(items) + "</ul>"


def format_single_endnote_zh(n: dict, backlink_id: str, location: str) -> str:
    """Formats a Chinese endnote with a paragraph.sentence return reference."""
    term, py, en_gloss, note = html.escape(n["term"]), html.escape(n["pinyin"]), html.escape(n["english_anchor"]), html.escape(n["note"])
    return f'<li><span class="note-lead"><strong>{term}</strong> <em>({py}, {en_gloss})</em></span><span class="note-body">{note} <a href="#{backlink_id}" class="backlink" title="Return to text">[{location}&#8617;]</a></span></li>'


def format_single_endnote_en(n: dict, backlink_id: str, location: str) -> str:
    """Formats an English endnote with a paragraph.sentence return reference."""
    term, py, en_gloss, note = html.escape(n["term"]), html.escape(n["pinyin"]), html.escape(n["english_anchor"]), html.escape(n["note"])
    return f'<li><span class="note-lead"><strong>{en_gloss}</strong> <em>({term}, {py})</em></span><span class="note-body">{note} <a href="#{backlink_id}" class="backlink" title="Return to text">[{location}&#8617;]</a></span></li>'


BREAK_PUNCT_ZH = set("，、；：。")
ZH_TO_EN_BREAK = str.maketrans({
    "，": ",",
    "、": ",",
    "；": ";",
    "：": ":",
    "。": ".",
})

def align_phrases_with_sentence(sent_zh: str, phrases: List[dict]) -> tuple[List[dict], str]:
    """Aligns PhraseChunk items against sent_zh, recovering omitted break punctuation outside <a> links."""
    aligned = []
    cur = 0
    n = len(sent_zh)

    for ph in phrases:
        ph_zh = ph["chinese"]
        prefix_chars = []
        while cur < n and sent_zh[cur] in BREAK_PUNCT_ZH and (not ph_zh or sent_zh[cur] != ph_zh[0]):
            prefix_chars.append(sent_zh[cur])
            cur += 1

        link_start = cur
        link_chars = []
        suffix_start = None
        for ch in ph_zh:
            while cur < n and sent_zh[cur] != ch and sent_zh[cur] in BREAK_PUNCT_ZH:
                if not link_chars:
                    prefix_chars.append(sent_zh[cur])
                    link_start = cur + 1
                elif suffix_start is None:
                    suffix_start = cur
                cur += 1
            if cur >= n or sent_zh[cur] != ch:
                raise ValueError(
                    f"Cannot align phrase {ph_zh!r} with sentence {sent_zh!r} at offset {cur}."
                )
            if not link_chars and ch in BREAK_PUNCT_ZH:
                prefix_chars.append(ch)
                link_start = cur + 1
            elif suffix_start is None:
                link_chars.append(ch)
            cur += 1

        prefix = "".join(prefix_chars)
        link_text = "".join(link_chars)
        suffix = "" if suffix_start is None else sent_zh[suffix_start:cur]
        aligned.append({
            "prefix": prefix,
            "link_text": link_text,
            "suffix": suffix,
            "pinyin": ph.get("pinyin", ""),
            "span": (link_start, cur),
        })

    trailing = sent_zh[cur:]
    return aligned, trailing

def reconstruct_sentence_pinyin(aligned: List[dict], trailing: str) -> str:
    """Joins phrase pinyin chunks with break punctuation restored for the sentence popup."""
    tokens: List[str] = []
    for seg in aligned:
        prefix_en = seg["prefix"].translate(ZH_TO_EN_BREAK)
        if prefix_en and tokens:
            tokens[-1] = f"{tokens[-1]}{prefix_en}"

        py = seg["pinyin"].strip()
        suffix_punct = "".join(ch for ch in seg["suffix"] if ch in BREAK_PUNCT_ZH).translate(ZH_TO_EN_BREAK)
        if suffix_punct:
            if py.endswith(("”", "’")):
                py = f"{py[:-1]}{suffix_punct}{py[-1]}"
            else:
                py = f"{py}{suffix_punct}"
        if py:
            tokens.append(py)

    trailing_punct = "".join(ch for ch in trailing if ch in BREAK_PUNCT_ZH).translate(ZH_TO_EN_BREAK)
    if trailing_punct and tokens:
        if tokens[-1].endswith(("”", "’")):
            tokens[-1] = f"{tokens[-1][:-1]}{trailing_punct}{tokens[-1][-1]}"
        else:
            tokens[-1] = f"{tokens[-1]}{trailing_punct}"
    return " ".join(tokens).strip()

def note_fits_span(note: dict, span_start: int, span_end: int) -> bool:
    """True when all char_spans of a note fall within [span_start, span_end)."""
    char_spans = note.get("char_spans") or []
    if not char_spans:
        return False
    return all(span_start <= cs[0] and cs[1] <= span_end for cs in char_spans)

def highlight_spans(
    raw_text: str,
    notes: List[dict],
    span_key: str,
    hl_class: str,
    sep_class: str,
    offset: int = 0,
    normalize_zh: bool = False,
) -> str:
    """Renders raw_text with HTML escaping, wrapping notes' span_key offsets in hl_class.

    Adjacent runs belonging to disjoint notes are split into separate spans with sep_class so
    underlines do not visually merge across distinct adjacent terms.
    """
    n = len(raw_text)
    if n == 0:
        return ""

    def render(s: str) -> str:
        return html.escape(normalize_zh_width(s) if normalize_zh else s)

    note_at: List[set[int]] = [set() for _ in range(n)]
    has_any = False
    for ni, note in enumerate(notes):
        for cs in note.get(span_key) or []:
            s = max(0, cs[0] - offset)
            e = min(n, cs[1] - offset)
            for pos in range(s, e):
                note_at[pos].add(ni)
                has_any = True

    if not has_any:
        return render(raw_text)

    parts: List[str] = []
    pos = 0
    while pos < n:
        if not note_at[pos]:
            end = pos + 1
            while end < n and not note_at[end]:
                end += 1
            parts.append(render(raw_text[pos:end]))
            pos = end
        else:
            sep = pos > 0 and bool(note_at[pos - 1])
            end = pos + 1
            while end < n and note_at[end] and not note_at[end - 1].isdisjoint(note_at[end]):
                end += 1
            cls = f"{hl_class} {sep_class}" if sep else hl_class
            parts.append(f'<span class="{cls}">{render(raw_text[pos:end])}</span>')
            pos = end
    return "".join(parts)

def highlight_zh_spans(raw_text: str, notes: List[dict], offset: int = 0) -> str:
    """Highlights Chinese note spans in raw_text using full-width punctuation normalization."""
    return highlight_spans(
        raw_text,
        notes,
        span_key="char_spans",
        hl_class="zh-span-hl",
        sep_class="zh-span-sep",
        offset=offset,
        normalize_zh=True,
    )

def highlight_en_spans(raw_text: str, notes: List[dict], offset: int = 0) -> str:
    """Highlights English note spans in raw_text."""
    return highlight_spans(
        raw_text,
        notes,
        span_key="english_char_spans",
        hl_class="en-span-hl",
        sep_class="en-span-sep",
        offset=offset,
        normalize_zh=False,
    )

def build_chinese_chapter_html(chapter_num: int, title: str, records: List[dict]) -> tuple[str, list[str]]:
    """
    Chinese-only chapter:
    - Tapping a phrase pops up its pinyin + vocabulary/grammar notes for terms inside that phrase.
    - Tapping [N] pops up the full Chinese sentence + pinyin + cultural/spanning notes.
    - Every endnote uses the unified layout: Bold Chinese (pinyin, English) followed by note and [para.sent↩].
    """
    body_parts = [f'<h1 class="chapter-title">{html.escape(title)}</h1>']
    hidden_popups = []
    visible_endnotes = []
    phrase_counter = 1
    sent_counter = 1
    para_counter = 1

    for rec in records:
        sentences = rec["annotation"].get("sentences", [])
        para_tokens = []

        para_tokens.append(f'<span class="para-num">¶{para_counter}</span>')
        sent_in_para = 1

        for sent in sentences:
            if sent_in_para > 1 and sent_in_para % 5 == 0:
                para_tokens.append(f'<span class="s-num">.{sent_in_para:02d}</span>')

            phrases = sent.get("phrases") or [
                {"chinese": sent["chinese"], "pinyin": sent.get("pinyin", "")}
            ]
            aligned, trailing = align_phrases_with_sentence(sent["chinese"], phrases)
            notes_list = sent.get("notes", [])
            matched_note_ids = set()
            note_id_to_backlink = {}

            # 1. Phrase tap targets -> Pinyin + vocabulary/grammar notes within phrase char_spans
            for seg in aligned:
                prefix_html = html.escape(normalize_zh_width(seg["prefix"]))
                zh = html.escape(normalize_zh_width(seg["link_text"]))
                suffix_html = html.escape(normalize_zh_width(seg["suffix"]))
                py = html.escape(seg["pinyin"])
                p_start, p_end = seg["span"]
                ref_id = f"zh-ref-c{chapter_num}-p{phrase_counter}"
                note_id = f"zh-py-c{chapter_num}-p{phrase_counter}"

                phrase_notes = []
                for i, n in enumerate(notes_list):
                    if n.get("category") in ("vocabulary", "grammar") and note_fits_span(n, p_start, p_end):
                        phrase_notes.append(n)
                        matched_note_ids.add(i)
                        if i not in note_id_to_backlink:
                            note_id_to_backlink[i] = ref_id

                phrase_notes_html = format_notes_list_zh(phrase_notes)
                phrase_head_zh = highlight_zh_spans(
                    sent["chinese"][p_start:p_end], phrase_notes, offset=p_start
                )

                para_tokens.append(
                    f'{prefix_html}<a id="{ref_id}" href="popups.xhtml#{note_id}" epub:type="noteref" class="zh-phrase">{zh}</a>{suffix_html}'
                )
                hidden_popups.append(
                    f'<aside id="{note_id}" epub:type="footnote" class="popup-entry">'
                    f'<div><span class="note-head-zh">{phrase_head_zh}</span></div>'
                    f'<div><span class="note-head-py en-note" lang="en">({py})</span></div>'
                    f"{phrase_notes_html}"
                    f"</aside>"
                )
                phrase_counter += 1

            if trailing:
                para_tokens.append(html.escape(normalize_zh_width(trailing)))

            # 2. Sentence [N] tap target -> Unified Chinese sentence (pinyin) + cultural/spanning notes
            sentence_notes = [
                n for i, n in enumerate(notes_list)
                if n.get("category") == "cultural" or i not in matched_note_ids
            ]

            if sentence_notes:
                s_ref_id = f"zh-ref-c{chapter_num}-s{sent_counter}"
                s_note_id = f"zh-sent-c{chapter_num}-s{sent_counter}"

                grid_cells = 2 if sent_counter < 100 else 3
                para_tokens.append(
                    f'<a id="{s_ref_id}" href="popups.xhtml#{s_note_id}" epub:type="noteref"'
                    f'class="zh-sent-ref" style="width: {grid_cells}ic;">[{sent_counter}]</a>'
                )

                zh_sent = highlight_zh_spans(sent["chinese"], sentence_notes, offset=0)
                sent_py = html.escape(reconstruct_sentence_pinyin(aligned, trailing))
                sent_notes_html = format_notes_list_zh(sentence_notes)

                hidden_popups.append(
                    f'<aside id="{s_note_id}" epub:type="footnote" class="popup-entry">'
                    f'<div><span class="note-head-zh">{zh_sent}</span></div>'
                    f'<div><span class="note-head-py en-note" lang="en">({sent_py})</span></div>'
                    f"{sent_notes_html}"
                    f"</aside>"
                )

                sent_counter += 1

            # 3. Append to visible endnotes in their original JSON order
            for i, n in enumerate(notes_list):
                backlink = note_id_to_backlink.get(i, f"zh-ref-c{chapter_num}-s{sent_counter - 1}" if sentence_notes else "")
                if backlink:
                    location = f"{para_counter}.{sent_in_para:02d}"
                    visible_endnotes.append(format_single_endnote_zh(n, backlink, location))

            sent_in_para += 1

        body_parts.append(f'<p class="zh-para">{"".join(para_tokens)}</p>')
        para_counter += 1

    if visible_endnotes:
        body_parts.append('<section epub:type="endnotes" class="endnotes-section">')
        body_parts.append(f'<h2 id="zh-notes-c{chapter_num}" class="notes-heading">Notes</h2>')
        body_parts.append('<ul lang="en" class="en-note">')
        body_parts.extend(visible_endnotes)
        body_parts.append('</ul>')
        body_parts.append("</section>")

    return "\n".join(body_parts), hidden_popups


EN_ABBREV_RE = re.compile(r"\b(Mr|Mrs|Ms|Dr|St)\.")
EN_SENT_SPLIT_RE = re.compile(r"([.!?][”’\"'\)]?)\s+(?=[A-Z“\"‘'(])")
EN_CLOSING_DELIM = {"“": "”", "‘": "’", "(": ")"}

def split_english_sentences(text: str, semicolon_threshold: int = 180) -> List[tuple[int, int]]:
    """Splits an English passage into (start, end) character spans at sentence boundaries,
    and splits sentences longer than semicolon_threshold at internal semicolons.
    """
    if not text:
        return []

    protected = EN_ABBREV_RE.sub(lambda m: f"{m.group(1)}\x00", text)
    sent_spans: List[tuple[int, int]] = []
    start = 0
    for m in EN_SENT_SPLIT_RE.finditer(protected):
        end = m.end(1)
        if end > start:
            sent_spans.append((start, end))
        start = m.end()
    if start < len(text):
        sent_spans.append((start, len(text)))

    final_spans: List[tuple[int, int]] = []
    for s, e in sent_spans:
        if e - s > semicolon_threshold and ";" in text[s:e]:
            sub_start = s
            for m in re.finditer(r";\s+", text[s:e]):
                sub_end = s + m.start() + 1
                if sub_end > sub_start:
                    final_spans.append((sub_start, sub_end))
                sub_start = s + m.end()
            if sub_start < e:
                final_spans.append((sub_start, e))
        else:
            final_spans.append((s, e))

    return final_spans

def _advance_delim_stack(text: str, start: int, end: int, stack: List[str]) -> None:
    """Tracks open quotes/parentheses across text[start:end], distinguishing apostrophes from closing ’."""
    n = len(text)
    for idx in range(start, end):
        ch = text[idx]
        if ch in ("“", "("):
            stack.append(ch)
        elif ch == "”":
            for k in range(len(stack) - 1, -1, -1):
                if stack[k] == "“":
                    del stack[k]
                    break
        elif ch == ")":
            for k in range(len(stack) - 1, -1, -1):
                if stack[k] == "(":
                    del stack[k]
                    break
        elif ch == "‘":
            stack.append("‘")
        elif ch == "’":
            next_ch = text[idx + 1] if idx + 1 < n else ""
            if "‘" in stack and not next_ch.isalpha():
                for k in range(len(stack) - 1, -1, -1):
                    if stack[k] == "‘":
                        del stack[k]
                        break

def synthesize_en_header_delimiters(en: str, u_start: int, u_end: int) -> tuple[str, str]:
    """Builds balanced opening/closing quotes/parens and ellipses for a synthesized English unit header."""
    stack: List[str] = []
    _advance_delim_stack(en, 0, u_start, stack)
    open_at_start = list(stack)
    _advance_delim_stack(en, u_start, u_end, stack)
    open_at_end = list(stack)

    if open_at_start:
        prefix = "".join(open_at_start) + "… "
    elif u_start > 0 and en[:u_start].rstrip().endswith(";"):
        prefix = "… "
    else:
        prefix = ""

    if open_at_end:
        closers = "".join(EN_CLOSING_DELIM[d] for d in reversed(open_at_end))
        suffix = " …" + closers
    elif en[u_start:u_end].rstrip().endswith(";"):
        suffix = " …"
    else:
        suffix = ""

    return prefix, suffix

def _fallback_english_spans(note: dict, en: str) -> List[List[int]]:
    """Fallback span lookup when an older JSONL lacks english_char_spans."""
    anchor = note.get("english_anchor", "")
    if not anchor:
        return []
    pieces = [p.strip("“”‘’\"' ") for p in anchor.split("…") if p.strip()]
    if not pieces:
        return []
    offs: List[List[int]] = []
    cursor = 0
    for p in pieces:
        m = re.search(re.escape(p), en[cursor:], re.IGNORECASE)
        if not m:
            return []
        s_idx = cursor + m.start()
        e_idx = cursor + m.end()
        offs.append([s_idx, e_idx])
        cursor = e_idx
    return offs

def build_english_chapter_html(chapter_num: int, title: str, records: List[dict]) -> tuple[str, list[str]]:
    """English-only chapter: smooth prose with [N] markers synthesized at English sentence boundaries for cultural notes."""
    body_parts = [f'<h1 class="chapter-title">{html.escape(title)}</h1>']
    hidden_popups = []
    visible_endnotes = []
    note_counter = 1
    para_counter = 1

    for rec in records:
        sentences = rec["annotation"].get("sentences", [])
        para_tokens = []

        para_tokens.append(f'<span class="para-num">¶{para_counter}</span>')
        sent_in_para = 1

        for sent in sentences:
            if sent_in_para > 1 and sent_in_para % 5 == 0:
                para_tokens.append(f'<span class="s-num">.{sent_in_para:02d}</span>')

            raw_en = sent["english"]
            lstrip_len = len(raw_en) - len(raw_en.lstrip())
            en = raw_en.strip()
            cultural_notes = [
                n for n in sent.get("notes", []) if n.get("category") == "cultural"
            ]

            if not cultural_notes:
                para_tokens.append(f"{html.escape(en)} ")
                sent_in_para += 1
                continue

            base_units = split_english_sentences(en)
            if not base_units:
                base_units = [(0, len(en))]

            # Normalize spans into `en` coordinate space (with fallback if missing)
            resolved_notes = []
            for n in cultural_notes:
                raw_spans = n.get("english_char_spans")
                if raw_spans:
                    spans = [[max(0, cs[0] - lstrip_len), max(0, cs[1] - lstrip_len)] for cs in raw_spans]
                else:
                    spans = _fallback_english_spans(n, en)
                resolved_notes.append((n, spans))

            # Map each note to base_units; merge adjacent units if a single note spans multiple units
            uf = list(range(len(base_units)))
            def find(x: int) -> int:
                while uf[x] != x:
                    uf[x] = uf[uf[x]]
                    x = uf[x]
                return x

            note_unit_targets = []
            for n, spans in resolved_notes:
                hits = [
                    ui for ui, (us, ue) in enumerate(base_units)
                    if any(not (ce <= us or cs >= ue) for cs, ce in spans)
                ]
                if not hits:
                    hits = [len(base_units) - 1]
                first_h, last_h = hits[0], hits[-1]
                r = find(first_h)
                for k in range(first_h + 1, last_h + 1):
                    uf[find(k)] = r
                note_unit_targets.append((first_h, n, spans))

            # Reconstruct contiguous merged units in left-to-right order
            merged_groups: List[tuple[int, int, List[tuple[dict, List[List[int]]]]]] = []
            root_to_group_idx: dict[int, int] = {}
            for ui, (us, ue) in enumerate(base_units):
                r = find(ui)
                if r not in root_to_group_idx:
                    root_to_group_idx[r] = len(merged_groups)
                    merged_groups.append((us, ue, []))
                else:
                    gi = root_to_group_idx[r]
                    prev_s, _prev_e, g_notes = merged_groups[gi]
                    merged_groups[gi] = (prev_s, ue, g_notes)

            for first_h, n, spans in note_unit_targets:
                gi = root_to_group_idx[find(first_h)]
                merged_groups[gi][2].append((n, spans))

            location = f"{para_counter}.{sent_in_para:02d}"
            for gi, (u_start, u_end, unit_pairs) in enumerate(merged_groups):
                gap = en[u_end:merged_groups[gi + 1][0]] if gi + 1 < len(merged_groups) else " "
                unit_body = html.escape(en[u_start:u_end])

                if unit_pairs:
                    ref_id = f"en-ref-c{chapter_num}-n{note_counter}"
                    note_id = f"en-note-c{chapter_num}-n{note_counter}"
                    para_tokens.append(
                        f'{unit_body}<a id="{ref_id}" href="popups.xhtml#{note_id}" epub:type="noteref" class="en-sent-ref">[{note_counter}]</a>{html.escape(gap)}'
                    )

                    unit_pairs = [
                        pair
                        for _idx, pair in sorted(
                            enumerate(unit_pairs),
                            key=lambda item: (
                                (item[1][1][0][0], item[1][1][-1][1], item[0])
                                if item[1][1]
                                else (u_end, u_end, item[0])
                            ),
                        )
                    ]
                    unit_notes_only = [n for n, _ in unit_pairs]
                    unit_notes_for_hl = [
                        {"english_char_spans": spans} for _, spans in unit_pairs if spans
                    ]
                    prefix, suffix = synthesize_en_header_delimiters(en, u_start, u_end)
                    head_mid = highlight_en_spans(en[u_start:u_end], unit_notes_for_hl, offset=u_start)
                    en_head_html = f"{html.escape(prefix)}{head_mid}{html.escape(suffix)}"
                    notes_html = format_notes_list_en(unit_notes_only)

                    hidden_popups.append(
                        f'<aside id="{note_id}" epub:type="footnote" class="popup-entry">'
                        f'<div lang="en" class="note-head-en en-note">{en_head_html}</div>'
                        f"{notes_html}"
                        f"</aside>"
                    )

                    for n in unit_notes_only:
                        visible_endnotes.append(format_single_endnote_en(n, ref_id, location))

                    note_counter += 1
                else:
                    para_tokens.append(f"{unit_body}{html.escape(gap)}")

            sent_in_para += 1

        body_parts.append(f'<p class="en-para">{"".join(para_tokens).strip()}</p>')
        para_counter += 1

    if visible_endnotes:
        body_parts.append('<section epub:type="endnotes" class="endnotes-section">')
        body_parts.append(f'<h2 id="en-notes-c{chapter_num}" class="notes-heading">Cultural &amp; Historical Notes</h2>')
        body_parts.append('<ul lang="en" class="en-note">')
        body_parts.extend(visible_endnotes)
        body_parts.append('</ul>')
        body_parts.append("</section>")

    return "\n".join(body_parts), hidden_popups


def main():
    parser = argparse.ArgumentParser(
        description="Build a dual Chinese/English annotated EPUB from an annotated JSONL file."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=INPUT_JSONL,
        help=f"Input JSONL path (default: {INPUT_JSONL}).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=OUTPUT_EPUB,
        help=f"Output EPUB path (default: {OUTPUT_EPUB}).",
    )
    args = parser.parse_args()

    input_jsonl = args.input
    output_epub = args.output

    if not input_jsonl.exists():
        raise FileNotFoundError(f"Could not find {input_jsonl}. Run generate.py first.")

    output_epub.parent.mkdir(parents=True, exist_ok=True)
    metadata, records = load_records(input_jsonl)
    front_matter, chapters = group_into_chapters(records)

    book = epub.EpubBook()
    book.set_identifier("fusheng-liuji-dual-v2")
    book.set_title(f"{metadata['title_zh']} — {metadata['title_en']}")
    book.set_language("zh")
    book.add_author(f"{metadata['author_en']} ({metadata['author_zh']})")

    style_item = epub.EpubItem(
        uid="style_eink",
        file_name="style/eink.css",
        media_type="text/css",
        content=EINK_CSS.encode("utf-8"),
    )
    book.add_item(style_item)

    all_popups = []
    zh_epub_chapters = []
    en_epub_chapters = []
    zh_toc_entries = []
    en_toc_entries = []

    title_item = epub.EpubHtml(
        title="Title Page",
        file_name="titlepage.xhtml",
        lang="zh-Hant",
    )

    title_item.add_item(style_item)
    title_item.content = build_title_page_html(metadata).encode("utf-8")
    book.add_item(title_item)

    for idx, ch in enumerate(chapters, start=1):
        # 1. Build Chinese Study Chapter
        zh_item = epub.EpubHtml(
            title=ch["zh_title"],
            file_name=f"zh_chap_{idx:02d}.xhtml",
            lang="zh-Hant",
        )
        zh_item.add_item(style_item)
        zh_html, zh_popups = build_chinese_chapter_html(idx, ch["zh_title"], ch["records"])
        all_popups.extend(zh_popups)
        zh_item.content = zh_html.encode("utf-8")
        book.add_item(zh_item)
        zh_epub_chapters.append(zh_item)
        if f'id="zh-notes-c{idx}"' in zh_html:
            zh_toc_entries.append(
                (zh_item, (epub.Link(f"{zh_item.file_name}#zh-notes-c{idx}", "Notes", f"zh-notes-c{idx}"),))
            )
        else:
            zh_toc_entries.append(zh_item)

        # 2. Build English Reading Chapter
        en_item = epub.EpubHtml(
            title=ch["en_title"],
            file_name=f"en_chap_{idx:02d}.xhtml",
            lang="en",
        )
        en_item.add_item(style_item)
        en_html, en_popups = build_english_chapter_html(idx, ch["en_title"], ch["records"])
        all_popups.extend(en_popups)
        en_item.content = en_html.encode("utf-8")
        book.add_item(en_item)
        en_epub_chapters.append(en_item)
        if f'id="en-notes-c{idx}"' in en_html:
            en_toc_entries.append(
                (en_item, (epub.Link(f"{en_item.file_name}#en-notes-c{idx}", "Cultural & Historical Notes", f"en-notes-c{idx}"),))
            )
        else:
            en_toc_entries.append(en_item)

    # 3. Create auxiliary popups file
    popups_item = epub.EpubHtml(
        title="Popups",
        file_name="popups.xhtml",
        lang="zh-Hant",
    )
    popups_item.add_item(style_item)
    popups_item.content = ('<div class="epub-popups">\n' + '\n'.join(all_popups) + '\n</div>').encode("utf-8")
    book.add_item(popups_item)

    # Hierarchical TOC: Top-level Chinese section + English section, each listing chapters with nested endnotes
    zh_section = epub.Section("原文 (Source Text)", href=zh_epub_chapters[0].file_name if zh_epub_chapters else "")
    en_section = epub.Section("English Translation", href=en_epub_chapters[0].file_name if en_epub_chapters else "")
    book.toc = (
        (zh_section, tuple(zh_toc_entries)),
        (en_section, tuple(en_toc_entries)),
    )
    book.add_item(epub.EpubNcx())

    nav_item = epub.EpubNav()
    nav_item.add_link(href="style/eink.css", rel="stylesheet", type="text/css")
    book.add_item(nav_item)
    book.spine = [title_item, nav_item] + zh_epub_chapters + en_epub_chapters + [(popups_item, 'no')]

    epub.write_epub(str(output_epub), book)
    print(f"Built {output_epub} with {len(chapters)} chapters in both Chinese and English sections.")


if __name__ == "__main__":
    main()
