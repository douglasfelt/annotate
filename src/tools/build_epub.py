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
nav > ol > li > span {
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
    font-weight: bold;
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
    """Separates pre-chapter title lines from the four scroll (卷) chapters."""
    front_matter = []
    chapters = []
    current = None

    for rec in records:
        orig = re.sub(r"\s+", " ", rec["original_paragraph"]).strip()
        if "卷" in orig and len(orig) <= 25 and not orig.endswith(("。", "！", "？", "」")):
            if current is not None and current["records"]:
                chapters.append(current)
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


def build_chinese_chapter_html(chapter_num: int, title: str, records: List[dict]) -> tuple[str, list[str]]:
    """
    Chinese-only chapter:
    - Tapping a phrase pops up its Chinese + pinyin + vocabulary/grammar notes for terms inside that phrase.
    - Tapping 〔N〕 pops up the full Chinese sentence + pinyin + cultural/spanning notes.
    - Every endnote uses the unified layout: Bold Chinese (pinyin) [↩] followed by optional bulleted notes.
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
            notes_list = sent.get("notes", [])
            matched_note_ids = set()
            note_id_to_backlink = {}

            # 1. Phrase tap targets -> Unified Chinese (pinyin) + vocabulary/grammar notes
            for ph in phrases:
                raw_zh = normalize_zh_width(ph["chinese"])
                zh = html.escape(raw_zh)
                py = html.escape(ph["pinyin"])
                ref_id = f"zh-ref-c{chapter_num}-p{phrase_counter}"
                note_id = f"zh-py-c{chapter_num}-p{phrase_counter}"

                phrase_notes = []
                for i, n in enumerate(notes_list):
                    if n.get("category") in ("vocabulary", "grammar") and n.get("term") in raw_zh:
                        phrase_notes.append(n)
                        matched_note_ids.add(i)
                        if i not in note_id_to_backlink:
                            note_id_to_backlink[i] = ref_id

                phrase_notes_html = format_notes_list_zh(phrase_notes)

                para_tokens.append(
                    f'<a id="{ref_id}" href="popups.xhtml#{note_id}" epub:type="noteref" class="zh-phrase">{zh}</a>'
                )
                hidden_popups.append(
                    f'<aside id="{note_id}" epub:type="footnote" class="popup-entry">'
                    f'<div><span class="note-head-py en-note" lang="en">({py})</span></div>'
                    f"{phrase_notes_html}"
                    f"</aside>"
                )
                phrase_counter += 1

            # 2. Sentence 〔N〕 tap target -> Unified Chinese sentence (pinyin) + cultural/spanning notes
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

                zh_sent = html.escape(normalize_zh_width(sent["chinese"]))
                sent_py = html.escape(
                    " ".join(ph["pinyin"] for ph in phrases).strip()
                )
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
        body_parts.append('<h2 class="notes-heading">Notes</h2>')
        body_parts.append('<ul lang="en" class="en-note">')
        body_parts.extend(visible_endnotes)
        body_parts.append('</ul>')
        body_parts.append("</section>")

    return "\n".join(body_parts), hidden_popups


def build_english_chapter_html(chapter_num: int, title: str, records: List[dict]) -> tuple[str, list[str]]:
    """English-only chapter: smooth prose with [N] markers only for cultural notes."""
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

            en = html.escape(sent["english"].strip())
            cultural_notes = [
                n for n in sent.get("notes", []) if n.get("category") == "cultural"
            ]

            if cultural_notes:
                ref_id = f"en-ref-c{chapter_num}-n{note_counter}"
                note_id = f"en-note-c{chapter_num}-n{note_counter}"
                para_tokens.append(
                    f'{en}<a id="{ref_id}" href="popups.xhtml#{note_id}" epub:type="noteref" class="en-sent-ref">[{note_counter}]</a> '
                )
                notes_html = format_notes_list_en(cultural_notes)

                hidden_popups.append(
                    f'<aside id="{note_id}" epub:type="footnote" class="popup-entry">'
                    f"{notes_html}"
                    f"</aside>"
                )

                location = f"{para_counter}.{sent_in_para:02d}"
                for n in cultural_notes:
                    visible_endnotes.append(format_single_endnote_en(n, ref_id, location))

                note_counter += 1
            else:
                para_tokens.append(f"{en} ")

            sent_in_para += 1

        body_parts.append(f'<p class="en-para">{"".join(para_tokens).strip()}</p>')
        para_counter += 1

    if visible_endnotes:
        body_parts.append('<section epub:type="endnotes" class="endnotes-section">')
        body_parts.append('<h2 class="notes-heading">Cultural &amp; Historical Notes</h2>')
        body_parts.append('<ul lang="en" class="en-note">')
        body_parts.extend(visible_endnotes)
        body_parts.append('</ul>')
        body_parts.append("</section>")

    return "\n".join(body_parts), hidden_popups


def main():
    if not INPUT_JSONL.exists():
        raise FileNotFoundError(f"Could not find {INPUT_JSONL}. Run generate.py first.")

    metadata, records = load_records(INPUT_JSONL)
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

    # 3. Create auxiliary popups file
    popups_item = epub.EpubHtml(
        title="Popups",
        file_name="popups.xhtml",
        lang="zh-Hant",
    )
    popups_item.add_item(style_item)
    popups_item.content = ('<div class="epub-popups">\n' + '\n'.join(all_popups) + '\n</div>').encode("utf-8")
    book.add_item(popups_item)

    # Hierarchical TOC: Top-level Chinese section + English section, each listing all chapters
    book.toc = (
        (epub.Section("原文 (Source Text)"), tuple(zh_epub_chapters)),
        (epub.Section("English Translation"), tuple(en_epub_chapters)),
    )
    book.add_item(epub.EpubNcx())

    nav_item = epub.EpubNav()
    nav_item.add_link(href="style/eink.css", rel="stylesheet", type="text/css")
    book.add_item(nav_item)
    book.spine = [title_item, nav_item] + zh_epub_chapters + en_epub_chapters + [(popups_item, 'no')]

    epub.write_epub(str(OUTPUT_EPUB), book)
    print(f"Built {OUTPUT_EPUB} with {len(chapters)} chapters in both Chinese and English sections.")


if __name__ == "__main__":
    main()
