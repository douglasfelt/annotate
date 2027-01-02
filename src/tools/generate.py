import argparse
import json
import re
import time
from pathlib import Path
from typing import List, Literal

from bs4 import BeautifulSoup
from dotenv import load_dotenv
from ebooklib import ITEM_DOCUMENT, epub
from openai import OpenAI
from pydantic import BaseModel, Field

# --- Paths & Environment ---
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

EPUB_PATH_NAME = "fusheng_liuji.epub"       # Path to your downloaded Gutenberg EPUB
OUTPUT_JSONL_NAME = "annotated_book.jsonl"  # Saves each paragraph incrementally
GLOSSARY_JSON_NAME = "glossary_cache.json"  # Persists explained terms if script restarts
MODEL = "gpt-6-luna"
REASONING_EFFORT = "medium"            # "low" or "medium" works well for classical idioms

EPUB_PATH = PROJECT_ROOT / "src" / "data" / "lzh" / EPUB_PATH_NAME
OUTPUT_JSONL = PROJECT_ROOT / "src" / "generated" / OUTPUT_JSONL_NAME
GLOSSARY_JSON = PROJECT_ROOT / "src" / "generated" / GLOSSARY_JSON_NAME

# --- Model Configuration ---
MODEL = "gpt-6-luna"
DEFAULT_REASONING_EFFORT = "medium"

client = OpenAI()

# --- Structured Output Schema ---
class BookMetadata(BaseModel):
    title_zh: str = Field(description="Original Chinese book title (stripped of Project Gutenberg boilerplate).")
    title_en: str = Field(description="Standard literary English title of the work.")
    author_zh: str = Field(description="Author's name in Chinese (including dynasty prefix if present, e.g. 清 沈復).")
    author_en: str = Field(description="Author's name romanized in English (e.g. Shen Fu).")
    source_note: str = Field(description="Short attribution line, e.g. 'Sourced from the Project Gutenberg eBook'.")


class PhraseChunk(BaseModel):
    chinese: str = Field(
        description=(
            "Clause or phrase segment split at natural break punctuation (such as ，；：。！？), "
            "with both leading and trailing comma/semicolon/colon/full-stop punctuation (，、；：。) omitted, "
            "while keeping ？, ！, quotation marks, brackets, and parentheses."
        )
    )
    pinyin: str = Field(
        description="Hanyu Pinyin with tone marks and natural word spacing for this phrase, with no leading or trailing comma, semicolon, colon, or period."
    )


class NoteItem(BaseModel):
    term: str = Field(
        description="The Chinese character, word, particle, idiom, or cultural term explained (in Chinese characters, never pinyin)."
    )
    source_spans: List[str] = Field(
        description=(
            "Exact verbatim substring(s) from THIS sentence's 'chinese' text corresponding to 'term', "
            "in left-to-right source order. Usually 1 item equal to 'term'; use 2+ items for discontinuous "
            "patterns or paired terms (e.g. ['與其', '不如'], ['翁', '姑'], ['負', '債']). "
            "Every string MUST appear verbatim in THIS sentence's 'chinese'."
        )
    )
    occurrence: int = Field(
        default=0,
        description=(
            "0-based occurrence index of source_spans[0] in THIS sentence's 'chinese' "
            "(0 = first occurrence, 1 = second occurrence, etc.)."
        ),
    )
    pinyin: str = Field(description="Pinyin with tone marks for this specific usage.")
    english_anchor: str = Field(
        description=(
            "The exact English word or phrase in this sentence's 'english' translation that corresponds to 'term' "
            "(matching exact capitalization in 'english', without trailing comma/period; or a concise 1–5 word English gloss "
            "if a grammar/vocabulary term is omitted in English)."
        )
    )
    english_spans: List[str] = Field(
        default_factory=list,
        description=(
            "Exact verbatim substring(s) from THIS sentence's 'english' text corresponding to 'english_anchor', "
            "in left-to-right order (case-sensitive). Required (1+ items) for all 'cultural' notes, and whenever "
            "'english_anchor' appears in 'english'. Use 2+ items when 'english_anchor' spans discontinuous words "
            "joined by '…' (e.g. ['rode', 'in a sedan chair'] for 'rode … in a sedan chair'). "
            "If a quoted title in 'english' has trailing punctuation inside the quotes (e.g. “The Western Wing,”), "
            "set english_spans to the inner text ['The Western Wing'] without the trailing comma. "
            "Leave empty [] ONLY when a 'grammar' or 'vocabulary' term is omitted in 'english'."
        ),
    )
    english_occurrence: int = Field(
        default=0,
        description=(
            "0-based occurrence index of english_spans[0] in THIS sentence's 'english' "
            "(0 = first occurrence, 1 = second occurrence, etc.)."
        ),
    )
    category: Literal["grammar", "vocabulary", "cultural"] = Field(
        description=(
            "'grammar' for classical particles, syntax, and pronouns; "
            "'vocabulary' for classical word senses or idioms (chengyu); "
            "'cultural' for Qing-dynasty customs, history, geography, or literary allusions."
        )
    )
    meaning: str = Field(description="Brief gloss of the specific meaning/grammar explained here (3-10 words).")
    note: str = Field(description="Detailed explanation for a Western reader.")

class SentenceAnnotation(BaseModel):
    sentence_index: int = Field(description="0-based index matching the input sentence [N].")
    chinese: str = Field(description="Exact original Chinese sentence [N], copied verbatim without modification.")
    phrases: List[PhraseChunk] = Field(
        description=(
            "This single sentence broken into shorter clause/phrase chunks (split on internal break punctuation like ，；：, "
            "keeping 、 intact unless a list is very long) with matching pinyin. Omit both leading and trailing break punctuation (，、；：。) "
            "from both 'chinese' and 'pinyin' in each chunk, while keeping ？, ！, quotation marks, brackets, and parentheses."
        )
    )
    english: str = Field(description="Natural, literary English translation of this specific sentence.")
    notes: List[NoteItem] = Field(
        default_factory=list,
        description=(
            "Thorough notes for Western readers explaining ONLY terms, grammar, or cultural context in this specific sentence, "
            "ordered strictly by their position in 'chinese'."
        )
    )

class ParagraphAnnotation(BaseModel):
    sentences: List[SentenceAnnotation]

# --- System Prompt ---
SYSTEM_PROMPT = """You are an expert translator, sinologist, and annotator of Qing-dynasty semi-classical Chinese (wenyan mixed with vernacular), specializing in Shen Fu's 'Six Records of a Floating Life' (浮生六記).

You will be given the full current paragraph for context, followed by an indexed list of pre-split sentences `[0]` .. `[N-1]` to annotate.
For EACH indexed sentence `[i]`:
1. Return one `SentenceAnnotation` with matching `sentence_index` and exact verbatim `chinese` (never drop, add, or alter any character or punctuation). Return ALL `N` sentences in order `0 .. N-1`.
2. Split that sentence into shorter clause-level phrase chunks at break punctuation (`，；：。！？`—keep `、` unsplit unless an enumerated list would make a chunk longer than ~15 characters) so long classical sentences are easy to follow. Omit any leading or trailing comma/semicolon/colon/full-stop punctuation (`，、；：。`) from each `PhraseChunk.chinese` (never leave `：` or `，` at the start of the next phrase or before a trailing closing quote `」』`) and omit the corresponding leading or trailing `, ; : .` from `PhraseChunk.pinyin`. When splitting at `：`, keep opening quotation marks (`「『`) attached to the quoted phrase they introduce (e.g., split `乃笑睨芸曰：「頃我索粥` into `乃笑睨芸曰` and `「頃我索粥`, not `：「頃我索粥` and not `乃笑睨芸曰：「` + `頃我索粥`), keep `？`/`！`, quotation marks (`「」『』`), book-title brackets (`《》`), and parentheses (`（）`) in `PhraseChunk.chinese`, and preserve all other characters verbatim.
3. Provide a fluent, faithful English translation of that sentence that flows naturally with surrounding sentences in the paragraph.
   - NARRATIVE VOICE & PRONOUN CONSISTENCY: This work is an autobiographical first-person memoir narrated by Shen Fu (余 / 吾 = "I"). Pre-modern Chinese frequently omits subjects and pronouns across long stretches of text. Whenever a verb lacks an explicit subject and refers to the narrator (Shen Fu) or the narrator and his wife Yun (芸) together, consistently supply first-person pronouns ("I", "me", "my", "we", "us", "our"). NEVER drift into third-person ("he", "she", "they", "them") for actions performed by Shen Fu or the couple together unless the text explicitly shifts to describing third parties alone.
   - QUOTATIONS: Every input sentence is already quote-balanced. Ensure English curly double quotes (“ ”) are balanced within each sentence, and render inner 『...』 quotes using curly single quotes (‘...’).
4. Provide thorough, informative notes for Western readers for terms/constructions occurring IN THAT SENTENCE ONLY, ordered strictly in left-to-right order of their appearance in `chinese`. Classify each note into exactly one of three categories:
   - "grammar": Classical pronouns on first appearance (e.g., 余 yú for 'I', 吾 wú, 君 jūn, 汝 rǔ), classical particles and function words (e.g., 之 zhī, 者 zhě, 也 yě, 矣 yǐ, 焉 yān, 哉 zāi, 而 ér, 以 yǐ, 其 qí), and classical syntactic patterns, explaining how they differ from modern Mandarin.
   - "vocabulary": Individual characters or words used in an older classical sense that differs from modern Mandarin, as well as four-character idioms (chengyu) and figurative expressions.
   - "cultural": Qing-dynasty social customs, historical context, Suzhou/regional geography, architecture/gardens, clothing, extended family relationships, and classical literary allusions.  Identify the author and dynasty of all referenced works.
  Also:
    - Always populate `source_spans` with exact verbatim substring(s) from THIS sentence's `chinese` text (in source order) corresponding to `term`, and set `occurrence` to the 0-based occurrence index of `source_spans[0]` in THIS sentence's `chinese` (0 for the first occurrence, 1 for the second, etc.). Never cite words from neighboring sentences.
    - Always populate `english_anchor` with the exact English phrase from your translation that the note explains (with exact matching capitalization and no trailing comma/period inside quotes), and write the note so it reads smoothly alongside the English text.
    - Populate `english_spans` with exact verbatim substring(s) from THIS sentence's `english` text corresponding to `english_anchor` (case-sensitive, in left-to-right order, without trailing comma/period inside quotes) and set `english_occurrence` to the 0-based occurrence index of `english_spans[0]` in `english`. `english_spans` is REQUIRED for every `cultural` note and whenever `english_anchor` appears in `english`; leave `english_spans` empty `[]` ONLY when a `grammar` or `vocabulary` term is omitted in `english`.
    - Avoid comments in the notes about the author's intent in describing things a certain way; focus on the more general use of the term.
    - When explaining traditional dates (e.g. "Guǐwèi year of the Qiánlóng reign") always provide the Western equivalent date/year)


STYLE CONVENTIONS FOR ENGLISH TRANSLATIONS & NOTES:
- Pinyin orthography: Use standard Hanyu Pinyin with tone marks in pinyin fields and notes. Join syllables within multi-syllable words (e.g., "Yǐwèi", "Qiánlóng", "Sūzhōu") and capitalize proper nouns, personal names, place names, reign eras, and cyclical year names (e.g., "Yǐwèi year of the Qiánlóng reign").
- Ellipses: In Chinese text (including `term` and Chinese patterns/citations inside `note`), always use the double Chinese ellipsis `……` (two `…`, no spaces). In Latin text (Pinyin fields, `english_anchor`, `english`, and English/Pinyin portions of `note`), always use a single typographic ellipsis `…` (never `……` or `...`), spaced on both sides when standing for omitted words (e.g., `rú … rán`, `rather than … better to`, `why … instead`).
- Quotation marks & literary titles: Always use typographic curly double quotes (“ ”) and curly single quotes/apostrophes (‘ ’)—never straight ASCII quotes (" or '). Format titles of books, poems, and plays in Title Case enclosed in curly double quotes (e.g., “Song of the Pipa” or “Romance of the Western Chamber”)—or curly single quotes (‘...’) when nested inside an open double-quoted speech—rather than raw Chinese book-title brackets 《》 inside English prose.
- Chapter and volume headings: Do NOT enclose translated chapter, volume, or section headings (or their subtitles) in quotation marks unless quotes appear in the Chinese source text, and omit trailing periods. For headings structured as 第X卷 … (e.g., 第一卷 閨房記樂), omit translating 卷 (“Volume”/“Book”) and format them consistently in Title Case using just the English ordinal/number word followed by a colon (e.g., One: The Joys of the Inner Chambers).

CRITICAL RULE ON REPETITION:
You will be given a running list of (term | pinyin | meaning) entries ALREADY explained earlier in the book.
- Before creating ANY note, check if `term` is already in that list.
- If `term` is already listed with the same basic meaning or grammatical role—even if phrased slightly differently—SKIP IT.
- Only add a new note for an already-listed `term` if it is used as a completely different part of speech or unrelated meaning.
"""

def generate_book_metadata(epub_path: Path, reasoning_effort: str) -> dict:
    """Extracts Dublin Core metadata from the EPUB and translates title/author via gpt-6-luna."""
    book = epub.read_epub(str(epub_path))
    titles = book.get_metadata("DC", "title")
    creators = book.get_metadata("DC", "creator")
    publishers = book.get_metadata("DC", "publisher")
    rights = book.get_metadata("DC", "rights")
    sources = book.get_metadata("DC", "source")
    identifiers = book.get_metadata("DC", "identifier")

    raw_title = titles[0][0] if titles else ""
    clean_title = re.sub(
        r"^The Project Gutenberg eBook of\s*", "", raw_title, flags=re.IGNORECASE
    ).strip()
    raw_author = creators[0][0] if creators else ""

    # Check Dublin Core metadata, opening paragraphs, and raw front-matter HTML for Project Gutenberg attribution
    all_meta_text = " ".join(
        str(x[0]) for x in (titles + publishers + rights + sources + identifiers)
    ).lower()
    opening_paras = extract_chinese_paragraphs(epub_path)[:2]
    raw_front_html = ""
    for item_id, _linear in book.spine[:3]:
        item = book.get_item_with_id(item_id)
        if item and item.get_type() == ITEM_DOCUMENT:
            raw_front_html += item.get_content().decode("utf-8", errors="ignore").lower()
    is_gutenberg = (
        "gutenberg" in all_meta_text
        or "gutenberg" in raw_front_html
        or any("gutenberg" in p.lower() for p in opening_paras)
    )

    prompt = f"""Extract and translate the bibliographic metadata for this Chinese literary work into English and Chinese.
Raw EPUB Title: {clean_title or '[Unknown — infer from text if needed]'}
Raw EPUB Creator: {raw_author or '[Unknown]'}
Opening Lines: {opening_paras}
Is Project Gutenberg source: {'Yes — set source_note to "Sourced from the Project Gutenberg eBook"' if is_gutenberg else 'No — set source_note to ""'}"""

    response = client.beta.chat.completions.parse(
        model=MODEL,
        reasoning_effort=reasoning_effort,
        messages=[
            {"role": "system", "content": "You are a Chinese literature bibliographer. Provide accurate Chinese and English titles and author names."},
            {"role": "user", "content": prompt},
        ],
        response_format=BookMetadata,
    )
    meta = response.choices[0].message.parsed
    data = meta.model_dump()
    if is_gutenberg and not data.get("source_note"):
        data["source_note"] = "Sourced from the Project Gutenberg eBook"
    return {"type": "metadata", **data}

TERMINAL_PUNCT = ("。", "！", "？", "」", "』", "…")
SENTENCE_END_PUNCT = ("。", "！", "？")
TRAILING_CLOSERS = ("」", "』", "”", "’", "）", ")", "〉", "》")

# Source-specific text patches applied after Gutenberg unwrap/merge and before sentence splitting.
# Keyed by EPUB filename so additional texts can each carry their own verified patches.
SOURCE_PATCHES: dict[str, list[dict[str, str]]] = {
    "fusheng_liuji.epub": [
        {
            "find": "於腰間折而縫之，外加馬褂。芸曰：「腳下將奈何？」",
            "replace": "於腰間折而縫之，外加馬褂。」芸曰：「腳下將奈何？」",
            "comment": (
                "Gutenberg omitted the closing quotation mark 」 (and an intervening speaker transition in standard editions) "
                "after 「惜妾非男子...外加馬褂。, leaving the quote unclosed before 芸曰：「腳下將奈何？」."
            ),
        },
        {
            "find": "更誰吹玉笛，落江城五月梅花。",
            "replace": "更誰吹玉笛，落江城五月梅花。」",
            "comment": (
                "Gutenberg omitted the closing quotation mark 」 at the end of the Yellow Crane Tower couplet "
                "in 楹對有云：「何時黃鶴重來...落江城五月梅花。"
            ),
        },
        {
            "find": "余年─十三，隨母歸寧",
            "replace": "余年一十三，隨母歸寧",
            "comment": "OCR/encoding artifact: box-drawing dash ─ (U+2500) for numeral 一 in 一十三 (age thirteen).",
        },
        {
            "find": "仰見─飛雲過天，變態萬狀。",
            "replace": "仰見一飛雲過天，變態萬狀。",
            "comment": "OCR/encoding artifact: box-drawing dash ─ (U+2500) for numeral 一 in 一飛雲過天.",
        },
        {
            "find": "然後起枝。─枝一節，七枝到頂",
            "replace": "然後起枝。一枝一節，七枝到頂",
            "comment": "OCR/encoding artifact: box-drawing dash ─ (U+2500) for numeral 一 in 一枝一節.",
        },
        {
            "find": "每屏─扇，用木梢二枝",
            "replace": "每屏一扇，用木梢二枝",
            "comment": "OCR/encoding artifact: box-drawing dash ─ (U+2500) for numeral 一 in 一扇.",
        },
        {
            "find": "妾若稍有生機─線，斷不敢驚君聽聞。",
            "replace": "妾若稍有生機一線，斷不敢驚君聽聞。",
            "comment": "OCR/encoding artifact: box-drawing dash ─ (U+2500) for numeral 一 in 一線.",
        },
        {
            "find": "洞口僅容─指，涓涓流水而已",
            "replace": "洞口僅容一指，涓涓流水而已",
            "comment": "OCR/encoding artifact: box-drawing dash ─ (U+2500) for numeral 一 in 一指.",
        },
        {
            "find": "就花下飲清茗─甌，即乘山輿",
            "replace": "就花下飲清茗一甌，即乘山輿",
            "comment": "OCR/encoding artifact: box-drawing dash ─ (U+2500) for numeral 一 in 一甌.",
        },
        {
            "find": "恐白字連篇耳(吳音呼別字為白字)。",
            "replace": "恐白字連篇耳（吳音呼別字為白字）。",
            "comment": "Normalize ASCII parentheses in editorial note to full-width （） matching the rest of the EPUB.",
        },
    ],
}

def patch_source(paragraphs: List[str], source_name: str) -> List[str]:
    """Applies verified, documented source patches for a given EPUB filename."""
    patches = SOURCE_PATCHES.get(source_name)
    if not patches:
        return paragraphs

    patched = list(paragraphs)
    for patch in patches:
        target = patch["find"]
        replacement = patch["replace"]
        match_indices = [i for i, p in enumerate(patched) if target in p]
        if len(match_indices) != 1:
            raise ValueError(
                f"Source patch for {source_name!r} expected 1 match for {target!r}, found {len(match_indices)}."
            )
        idx = match_indices[0]
        if patched[idx].count(target) != 1:
            raise ValueError(
                f"Source patch for {source_name!r} matched multiple times within paragraph {idx}: {target!r}"
            )
        patched[idx] = patched[idx].replace(target, replacement, 1)
    return patched

def split_sentences(text: str) -> List[str]:
    """Deterministically splits a Chinese paragraph into sentences, keeping 「...」/『...』 quotes and （...） parens intact."""
    if is_chapter_heading(text):
        return [text]

    sentences: List[str] = []
    buf: List[str] = []
    paren_depth = 0
    quote_depth = 0
    i = 0
    n = len(text)

    while i < n:
        ch = text[i]
        buf.append(ch)
        if ch in ("（", "(", "〈"):
            paren_depth += 1
        elif ch in ("）", ")", "〉"):
            if paren_depth > 0:
                paren_depth -= 1
            # Standalone parenthetical sentence, e.g. （豈意竟成讖語！） or （寮者，船頂之樓。）
            if (
                paren_depth == 0
                and quote_depth == 0
                and buf[0] in ("（", "(")
                and len(buf) >= 3
                and buf[-2] in SENTENCE_END_PUNCT
                and (i + 1 >= n or text[i + 1] not in ("，", "、", "；", "："))
            ):
                sentences.append("".join(buf))
                buf = []
        elif ch in ("「", "『"):
            quote_depth += 1
        elif ch in ("」", "』"):
            if quote_depth > 0:
                quote_depth -= 1
        elif ch in SENTENCE_END_PUNCT and paren_depth == 0:
            # Look ahead past consecutive terminal punct and trailing closers
            j = i + 1
            while j < n and text[j] in SENTENCE_END_PUNCT:
                j += 1
            qd_after = quote_depth
            pd_after = paren_depth
            k = j
            while k < n and text[k] in TRAILING_CLOSERS:
                if text[k] in ("」", "』") and qd_after > 0:
                    qd_after -= 1
                elif text[k] in ("）", ")", "〉") and pd_after > 0:
                    pd_after -= 1
                k += 1
            next_ch = text[k] if k < n else ""
            # Keep mid-sentence quoted expressions like 對曰：「？」者，「何」也。 together
            suppress = (k > j and next_ch in ("者", "，", "、", "；", "："))
            if qd_after == 0 and pd_after == 0 and not suppress:
                while i + 1 < k:
                    i += 1
                    ch2 = text[i]
                    buf.append(ch2)
                    if ch2 in ("」", "』") and quote_depth > 0:
                        quote_depth -= 1
                    elif ch2 in ("）", ")", "〉") and paren_depth > 0:
                        paren_depth -= 1
                sentences.append("".join(buf))
                buf = []
        i += 1

    if buf:
        sentences.append("".join(buf))
    return sentences

def split_long_paragraph(text: str, max_chars: int = 900) -> List[str]:
    """Fallback splitter only if a single real paragraph still exceeds max_chars."""
    if len(text) <= max_chars:
        return [text]
    sentences = split_sentences(text)
    chunks = []
    current = ""
    for sent in sentences:
        if current and len(current) + len(sent) > max_chars:
            chunks.append(current)
            current = sent
        else:
            current += sent
    if current:
        chunks.append(current)
    return chunks

def is_chapter_heading(text: str) -> bool:
    """True only for scroll/chapter headings containing '卷' (never short closing lines of paragraphs)."""
    cjk_count = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    if cjk_count < 2:
        return False
    return "卷" in text and len(text) <= 25 and not text.endswith(TERMINAL_PUNCT)

def extract_chinese_paragraphs(epub_path: Path) -> List[str]:
    """
    Extracts true Chinese paragraphs from Gutenberg EPUBs:
    - Skips Gutenberg header/title boilerplate.
    - Unwraps 30-char hard line wraps without inserting spaces.
    - Detects real paragraph endings where short lines (< 30 chars) end with terminal punctuation.
    - Merges <p> tags that Gutenberg split mid-sentence across page boundaries.
    """
    book = epub.read_epub(str(epub_path))
    raw_paragraphs = []

    for item_id, _linear in book.spine:
        item = book.get_item_with_id(item_id)
        if not item or item.get_type() != ITEM_DOCUMENT:
            continue

        soup = BeautifulSoup(item.get_content(), "html.parser")
        for tag in soup.find_all(["h1", "h2", "h3", "p"]):
            if tag.find_parent(["h1", "h2", "h3", "p"]):
                continue

            raw_text = tag.get_text()
            if "project gutenberg" in raw_text.lower() or raw_text.strip().startswith("Title:"):
                continue

            cjk_count = sum(1 for ch in raw_text if "\u4e00" <= ch <= "\u9fff")
            if cjk_count < 2:
                continue

            lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
            current_para = ""

            for ln in lines:
                ln_clean = re.sub(r"\s+", " ", ln).strip()
                if is_chapter_heading(ln_clean):
                    if current_para:
                        raw_paragraphs.append(current_para)
                        current_para = ""
                    raw_paragraphs.append(ln_clean)
                    continue

                ln_no_space = ln_clean.replace(" ", "")
                current_para += ln_no_space

                # A line shorter than the 30-char wrap width ending in terminal punctuation marks a paragraph break
                if len(ln_no_space) < 30 and current_para.endswith(TERMINAL_PUNCT):
                    raw_paragraphs.append(current_para)
                    current_para = ""

            if current_para:
                raw_paragraphs.append(current_para)

    # Merge any paragraphs that Gutenberg split mid-sentence across <p> tags
    merged = []
    buffer = ""
    for block in raw_paragraphs:
        if is_chapter_heading(block):
            if buffer:
                merged.append(buffer)
                buffer = ""
            merged.append(block)
            continue

        buffer = f"{buffer}{block}" if buffer else block
        if buffer.endswith(TERMINAL_PUNCT):
            merged.append(buffer)
            buffer = ""

    if buffer:
        merged.append(buffer)

    merged = patch_source(merged, epub_path.name)

    # Safety cap in case any single real paragraph is unusually long
    final_paragraphs = []
    for block in merged:
        if is_chapter_heading(block):
            final_paragraphs.append(block)
        else:
            final_paragraphs.extend(split_long_paragraph(block, max_chars=900))

    return final_paragraphs

def load_state(output_jsonl: Path, glossary_json: Path) -> tuple[int, bool, List[dict], set[int]]:
    """Returns (completed_paragraph_count, has_metadata, glossary, completed_indices)."""
    completed_count = 0
    has_metadata = False
    completed_indices: set[int] = set()

    if output_jsonl.exists():
        with open(output_jsonl, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                if rec.get("type") == "metadata":
                    has_metadata = True
                else:
                    completed_count += 1
                    if "paragraph_index" in rec:
                        completed_indices.add(rec["paragraph_index"])

    glossary = []
    if glossary_json.exists():
        with open(glossary_json, "r", encoding="utf-8") as f:
            glossary = json.load(f)

    return completed_count, has_metadata, glossary, completed_indices

def format_glossary(glossary: List[dict]) -> str:
    """Formats the running glossary in append-only order to maximize OpenAI prompt caching."""
    if not glossary:
        return "None yet (this is the start of the text)."
    return "\n".join(
        f"- {entry['term']} ({entry['pinyin']}): {entry['meaning']}"
        for entry in glossary
    )

BREAK_PUNCT_ZH = "，、；：。"
BREAK_PUNCT_PY = ",;:.，、；：。"
LEADING_BREAK_ZH_RE = re.compile(r"^([「『“‘]*)[，、；：。]+")
LEADING_BREAK_PY_RE = re.compile(r"^([“‘]*)\s*(?:[,;:，、；：。]|(?<!\.)\.(?!\.))+\s*")
TRAILING_BREAK_ZH_RE = re.compile(r"[，、；：。]+([」』”’]*)$")
TRAILING_BREAK_PY_RE = re.compile(r"\s*(?:[,;:，、；：。]|(?<!\.)\.(?!\.))+\s*([”’]*)$")

def strip_phrase_break_punct(sent: SentenceAnnotation) -> None:
    """Strips stray leading and trailing break punctuation (outside/adjacent to quotes) from phrases and pinyin."""
    for ph in sent.phrases:
        zh = LEADING_BREAK_ZH_RE.sub(r"\1", ph.chinese.strip())
        zh = TRAILING_BREAK_ZH_RE.sub(r"\1", zh).strip()
        ph.chinese = zh

        py = LEADING_BREAK_PY_RE.sub(r"\1", ph.pinyin.strip())
        py = TRAILING_BREAK_PY_RE.sub(r"\1", py).strip()
        ph.pinyin = py

ELLIPSIS_RUN_RE = re.compile(r"([ \t]*)(?:\.{3,}|…+)([ \t]*)")
CJK_ELLIPSIS_NEIGHBOR_PUNCT = set("。，「」『』、；：")

def _is_cjk_ellipsis_neighbor(ch: str) -> bool:
    return bool(ch) and ("\u4e00" <= ch <= "\u9fff" or ch in CJK_ELLIPSIS_NEIGHBOR_PUNCT)

def _is_latin_word(ch: str) -> bool:
    return bool(ch) and ch.isalnum() and not ("\u4e00" <= ch <= "\u9fff")

def normalize_ellipses(text: str, mode: Literal["zh", "latin", "mixed"]) -> str:
    """Normalizes ellipses: Chinese uses double ……; Latin/Pinyin/English uses typographic …."""
    if not text or ("…" not in text and "..." not in text):
        return text

    if mode == "zh":
        return ELLIPSIS_RUN_RE.sub("……", text)

    def repl(m: re.Match[str]) -> str:
        pre_ws, post_ws = m.group(1), m.group(2)
        left = text[m.start() - 1] if m.start() > 0 else ""
        right = text[m.end()] if m.end() < len(text) else ""

        if mode == "mixed" and (_is_cjk_ellipsis_neighbor(left) or _is_cjk_ellipsis_neighbor(right)):
            out_pre = (
                " "
                if (pre_ws and not _is_cjk_ellipsis_neighbor(left) and left not in ("", "“", "‘", "(", "["))
                else ""
            )
            out_post = (
                " "
                if (
                    post_ws
                    and not _is_cjk_ellipsis_neighbor(right)
                    and right not in ("", "”", "’", ")", "]", ",", ".", ";", ":", "?", "!")
                )
                else ""
            )
            return f"{out_pre}……{out_post}"

        need_pre = bool(pre_ws) or (_is_latin_word(left) and (_is_latin_word(right) or bool(post_ws)))
        if left in ("", "“", "‘", "(", "["):
            need_pre = False
        need_post = (
            bool(post_ws) and right not in ("", "”", "’", ")", "]", ",", ".", ";", ":", "?", "!")
        ) or (_is_latin_word(right) and (_is_latin_word(left) or bool(pre_ws)))
        if right in ("", "”", "’", ")", "]", ",", ".", ";", ":", "?", "!"):
            need_post = False

        return f"{' ' if need_pre else ''}…{' ' if need_post else ''}"

    return ELLIPSIS_RUN_RE.sub(repl, text)

def normalize_sentence_ellipses(sent: SentenceAnnotation) -> None:
    """Applies typographic ellipsis rules across sentence phrases, translation, and notes."""
    for ph in sent.phrases:
        ph.pinyin = normalize_ellipses(ph.pinyin, "latin")
    sent.english = normalize_ellipses(sent.english, "mixed")
    for n in sent.notes:
        n.term = normalize_ellipses(n.term, "zh")
        n.pinyin = normalize_ellipses(n.pinyin, "latin")
        n.english_anchor = normalize_ellipses(n.english_anchor, "mixed")
        n.meaning = normalize_ellipses(n.meaning, "mixed")
        n.note = normalize_ellipses(n.note, "mixed")

def resolve_note_spans(note: NoteItem, sentence_zh: str) -> tuple[List[tuple[int, int]], List[str]]:
    """Resolves NoteItem.source_spans + 0-based occurrence into [(start, end), ...] in sentence_zh."""
    if not note.source_spans or any(not sp for sp in note.source_spans):
        return [], [f"Note for {note.term!r} has empty source_spans."]

    span0 = note.source_spans[0]
    starts: List[int] = []
    pos = 0
    while True:
        found = sentence_zh.find(span0, pos)
        if found == -1:
            break
        starts.append(found)
        pos = found + len(span0)

    if not starts:
        return [], [
            f"Note for {note.term!r} has source_spans[0]={span0!r} which does not appear verbatim in {sentence_zh!r}."
        ]

    if note.occurrence < 0 or note.occurrence >= len(starts):
        return [], [
            f"Note for {note.term!r} has occurrence={note.occurrence}, but {span0!r} occurs {len(starts)} time(s) in {sentence_zh!r}."
        ]

    start0 = starts[note.occurrence]
    cursor = start0 + len(span0)
    offsets: List[tuple[int, int]] = [(start0, cursor)]

    for idx, sp in enumerate(note.source_spans[1:], start=1):
        found = sentence_zh.find(sp, cursor)
        if found == -1:
            return [], [
                f"Note for {note.term!r} has source_spans[{idx}]={sp!r} not found in order after offset {cursor} in {sentence_zh!r}."
            ]
        offsets.append((found, found + len(sp)))
        cursor = found + len(sp)

    return offsets, []

def resolve_english_spans(note: NoteItem, sentence_en: str) -> tuple[List[tuple[int, int]], List[str]]:
    """Resolves NoteItem.english_spans + 0-based english_occurrence into [(start, end), ...] in sentence_en."""
    if not note.english_spans:
        if note.category == "cultural":
            return [], [
                f"Cultural note for {note.term!r} (anchor={note.english_anchor!r}) must populate 'english_spans'."
            ]
        return [], []

    if any(not sp for sp in note.english_spans):
        return [], [f"Note for {note.term!r} has an empty string in 'english_spans'."]

    span0 = note.english_spans[0]
    pat0 = re.escape(span0)
    if span0[0].isascii() and span0[0].isalnum():
        pat0 = r"(?<![A-Za-z0-9])" + pat0
    if span0[-1].isascii() and span0[-1].isalnum():
        pat0 = pat0 + r"(?![A-Za-z0-9])"
    starts: List[int] = [m.start() for m in re.finditer(pat0, sentence_en)]

    if not starts:
        return [], [
            f"Note for {note.term!r} has english_spans[0]={span0!r} which does not appear verbatim as a whole phrase in {sentence_en!r}."
        ]

    if note.english_occurrence < 0 or note.english_occurrence >= len(starts):
        return [], [
            f"Note for {note.term!r} has english_occurrence={note.english_occurrence}, "
            f"but {span0!r} occurs {len(starts)} time(s) in {sentence_en!r}."
        ]

    start0 = starts[note.english_occurrence]
    cursor = start0 + len(span0)
    offsets: List[tuple[int, int]] = [(start0, cursor)]

    for idx, sp in enumerate(note.english_spans[1:], start=1):
        found = sentence_en.find(sp, cursor)
        if found == -1:
            return [], [
                f"Note for {note.term!r} has english_spans[{idx}]={sp!r} not found in order after offset {cursor} in {sentence_en!r}."
            ]
        offsets.append((found, found + len(sp)))
        cursor = found + len(sp)

    anchor_pieces = [p.strip() for p in note.english_anchor.split("…") if p.strip()]
    norm_anchor = [p.strip("“”‘’\"'") for p in anchor_pieces]
    norm_spans = [sp.strip("“”‘’\"'") for sp in note.english_spans]
    if norm_anchor != norm_spans:
        return [], [
            f"Note for {note.term!r} has english_anchor={note.english_anchor!r} which does not match "
            f"english_spans={note.english_spans!r} (check exact capitalization, wording, and trailing punctuation)."
        ]

    return offsets, []

def validate_annotation(
    result: ParagraphAnnotation,
    input_sentences: List[str],
) -> List[str]:
    """Validates 1-to-1 alignment, phrase preservation, balanced English quotes, and note source_spans."""
    errors: List[str] = []

    if len(result.sentences) != len(input_sentences):
        errors.append(
            f"Expected {len(input_sentences)} sentences, got {len(result.sentences)}."
        )
        return errors

    indices = [s.sentence_index for s in result.sentences]
    expected_indices = list(range(len(input_sentences)))
    if indices != expected_indices:
        errors.append(
            f"sentence_index list {indices} does not match expected {expected_indices}."
        )
        return errors

    break_table = str.maketrans("", "", BREAK_PUNCT_ZH)

    for i, (sent, expected_zh) in enumerate(zip(result.sentences, input_sentences)):
        if sent.chinese != expected_zh:
            errors.append(
                f"Sentence [{i}] 'chinese' was altered (expected {expected_zh!r}, got {sent.chinese!r})."
            )

        if not sent.phrases or any(not ph.chinese.strip() or not ph.pinyin.strip() for ph in sent.phrases):
            errors.append(f"Sentence [{i}] has empty 'phrases' or empty phrase 'pinyin'.")
        else:
            joined_no_break = "".join(ph.chinese for ph in sent.phrases).translate(break_table)
            expected_no_break = expected_zh.translate(break_table)
            if joined_no_break != expected_no_break:
                errors.append(
                    f"Sentence [{i}] 'phrases' characters/quotes do not match input "
                    f"(expected {expected_no_break!r}, got {joined_no_break!r})."
                )

        if '"' in sent.english:
            errors.append(
                f"Sentence [{i}] 'english' contains straight ASCII double quote \"; use curly “ ”."
            )

        depth = 0
        for ch in sent.english:
            if ch == "“":
                depth += 1
            elif ch == "”":
                depth -= 1
                if depth < 0:
                    errors.append(
                        f"Sentence [{i}] has an unmatched closing quote ” in English: {sent.english!r}"
                    )
                    break
        else:
            if depth != 0:
                errors.append(
                    f"Sentence [{i}] has unbalanced curly double quotes “/” in English: {sent.english!r}"
                )

        for n in sent.notes:
            _offsets, note_errs = resolve_note_spans(n, expected_zh)
            for err in note_errs:
                errors.append(f"Sentence [{i}]: {err}")
            _en_offsets, en_errs = resolve_english_spans(n, sent.english)
            for err in en_errs:
                errors.append(f"Sentence [{i}]: {err}")

    return errors

def sort_sentence_notes(result: ParagraphAnnotation) -> None:
    """Sorts each sentence's notes in left-to-right Chinese source order using resolved source_spans."""
    for sent in result.sentences:
        if len(sent.notes) <= 1:
            continue
        keyed = []
        for idx, note in enumerate(sent.notes):
            offsets, errs = resolve_note_spans(note, sent.chinese)
            sort_key = (offsets[0][0], offsets[-1][1], idx) if not errs and offsets else (len(sent.chinese), len(sent.chinese), idx)
            keyed.append((sort_key, note))
        keyed.sort(key=lambda item: item[0])
        sent.notes = [item[1] for item in keyed]

def annotate_paragraph(
    paragraph: str,
    prev_paragraph: str,
    glossary: List[dict],
    reasoning_effort: str,
    max_attempts: int = 4,
) -> tuple[ParagraphAnnotation, int, int]:
    """Calls gpt-6-luna with pre-split sentences, validation, and error-feedback retries.
    Returns (annotation, sentence_count, validation_retry_count)."""
    glossary_block = format_glossary(glossary)
    input_sentences = split_sentences(paragraph)

    heading_note = (
        " (CHAPTER HEADING — omit translating 卷 as Volume/Book and render 第X卷 as 'One:', 'Two:', etc.; do not enclose the translated title or subtitle in quotation marks, and omit any trailing period)"
        if is_chapter_heading(paragraph)
        else ""
    )

    numbered_sentences = "\n".join(
        f"[{i}] {s}"
        for i, s in enumerate(input_sentences)
    )

    user_prompt = f"""### ALREADY EXPLAINED TERMS (DO NOT REPEAT SAME MEANING)
{glossary_block}

### PREVIOUS PARAGRAPH (FOR CONTEXT ONLY — DO NOT TRANSLATE)
{prev_paragraph if prev_paragraph else "[Start of book]"}

### CURRENT PARAGRAPH (FULL CONTEXT){heading_note}
{paragraph}

### SENTENCES TO ANNOTATE (RETURN EXACTLY {len(input_sentences)} ITEMS IN ORDER 0..{len(input_sentences) - 1})
{numbered_sentences}"""

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    validation_retries = 0
    for attempt in range(max_attempts):
        try:
            response = client.beta.chat.completions.parse(
                model=MODEL,
                reasoning_effort=reasoning_effort,
                messages=messages,
                response_format=ParagraphAnnotation,
            )
        except Exception as e:
            if attempt == max_attempts - 1:
                raise
            print(f"\n  Retrying after API error: {e}")
            time.sleep(2 ** attempt)
            continue

        msg = response.choices[0].message
        parsed = msg.parsed
        if parsed is None:
            errors = ["Model returned no parsed ParagraphAnnotation (possible refusal)."]
        else:
            for sent in parsed.sentences:
                strip_phrase_break_punct(sent)
                normalize_sentence_ellipses(sent)
            errors = validate_annotation(parsed, input_sentences)

        if not errors:
            sort_sentence_notes(parsed)
            return parsed, len(input_sentences), validation_retries

        if attempt == max_attempts - 1:
            raise ValueError(
                f"Validation failed after {max_attempts} attempts: {'; '.join(errors)}"
            )

        validation_retries += 1
        print(f"\n  Validation retry {attempt + 1}/{max_attempts - 1}: {'; '.join(errors)}")
        raw_content = msg.content or (parsed.model_dump_json() if parsed else "{}")
        messages.append({"role": "assistant", "content": raw_content})
        messages.append({
            "role": "user",
            "content": (
                "Your previous JSON response failed validation. Fix ONLY these errors and return the complete corrected ParagraphAnnotation JSON:\n- "
                + "\n- ".join(errors)
            ),
        })

    raise RuntimeError("Unreachable")

def parse_indices(spec: str, total_paragraphs: int) -> List[int]:
    """Parses a comma-separated list of 0-based paragraph indices (preserving order, deduplicated)."""
    indices: List[int] = []
    seen: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        val = int(part)
        if val < 0 or val >= total_paragraphs:
            raise ValueError(
                f"Index {val} out of range (must be 0..{total_paragraphs - 1})."
            )
        if val not in seen:
            seen.add(val)
            indices.append(val)
    return indices

def main():
    parser = argparse.ArgumentParser(
        description="Annotate a Chinese EPUB with phrase-level pinyin, translation, and reader notes."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of new paragraphs to process in this run (e.g., --limit 3).",
    )
    parser.add_argument(
        "--reasoning",
        choices=["none", "low", "medium", "high", "max"],
        default=DEFAULT_REASONING_EFFORT,
        help=f"Reasoning effort level for {MODEL} (default: {DEFAULT_REASONING_EFFORT}).",
    )
    parser.add_argument(
        "--metadata-only",
        action="store_true",
        help="Generate only the book metadata JSON record and print it (or prepend if missing).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=OUTPUT_JSONL,
        help=f"Output JSONL path (default: {OUTPUT_JSONL}).",
    )
    parser.add_argument(
        "--glossary",
        type=Path,
        default=GLOSSARY_JSON,
        help=f"Glossary cache JSON path (default: {GLOSSARY_JSON}).",
    )
    parser.add_argument(
        "--indices",
        type=str,
        default=None,
        help="Comma-separated 0-based paragraph indices to annotate (e.g., --indices 1,8,16).",
    )
    args = parser.parse_args()

    if not EPUB_PATH.exists():
        raise FileNotFoundError(f"EPUB not found at {EPUB_PATH}. Update EPUB_PATH in generate.py.")

    output_jsonl = args.output
    glossary_json = args.glossary
    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    glossary_json.parent.mkdir(parents=True, exist_ok=True)

    paragraphs = extract_chinese_paragraphs(EPUB_PATH)
    print(f"Extracted {len(paragraphs)} Chinese paragraphs from {EPUB_PATH.name}.")

    start_idx, has_metadata, glossary, completed_indices = load_state(output_jsonl, glossary_json)

    if args.metadata_only:
        meta_record = generate_book_metadata(EPUB_PATH, args.reasoning)
        print(json.dumps(meta_record, ensure_ascii=False))
        if output_jsonl.exists() and not has_metadata:
            existing = output_jsonl.read_text(encoding="utf-8")
            output_jsonl.write_text(
                json.dumps(meta_record, ensure_ascii=False) + "\n" + existing,
                encoding="utf-8",
            )
            print(f"Prepended metadata record to {output_jsonl.name}.")
        elif not output_jsonl.exists():
            output_jsonl.write_text(
                json.dumps(meta_record, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(f"Wrote metadata record to new {output_jsonl.name}.")
        return

    if not has_metadata:
        meta_record = generate_book_metadata(EPUB_PATH, args.reasoning)
        with open(output_jsonl, "a", encoding="utf-8") as f:
            f.write(json.dumps(meta_record, ensure_ascii=False) + "\n")
        print(f"Saved metadata: {meta_record['title_zh']} / {meta_record['title_en']}")

    seen_keys = {(g["term"], g["pinyin"], g["meaning"]) for g in glossary}

    if args.indices is not None:
        target_indices = [
            i for i in parse_indices(args.indices, len(paragraphs))
            if i not in completed_indices
        ]
        if args.limit is not None:
            target_indices = target_indices[:args.limit]
    else:
        if start_idx > 0:
            print(f"Resuming from paragraph {start_idx + 1} with {len(glossary)} cached terms...")
        end_idx = len(paragraphs) if args.limit is None else min(len(paragraphs), start_idx + args.limit)
        target_indices = list(range(start_idx, end_idx))

    if not target_indices:
        print("Nothing new to process (all target paragraphs already annotated or --limit 0).")
        return

    total_sentences = 0
    total_retries = 0
    paragraphs_retried = 0

    for idx in target_indices:
        para = paragraphs[idx]
        prev_para = paragraphs[idx - 1] if idx > 0 else ""

        print(
            f"[{idx + 1}/{len(paragraphs)}] Annotating ({len(para)} chars, reasoning={args.reasoning})...",
            end=" ",
            flush=True,
        )

        result, sent_count, retries = annotate_paragraph(para, prev_para, glossary, args.reasoning)
        total_sentences += sent_count
        total_retries += retries
        if retries > 0:
            paragraphs_retried += 1

        new_terms = 0
        for sentence in result.sentences:
            for note_item in sentence.notes:
                key = (note_item.term.strip(), note_item.pinyin.strip(), note_item.meaning.strip())
                if key not in seen_keys:
                    seen_keys.add(key)
                    glossary.append({
                        "term": key[0],
                        "pinyin": key[1],
                        "meaning": key[2],
                    })
                    new_terms += 1

        annotation_dict = result.model_dump(
            exclude={
                "sentences": {
                    "__all__": {
                        "sentence_index": True,
                        "notes": {"__all__": {"occurrence", "english_occurrence"}},
                    }
                }
            }
        )
        for sent_obj, sent_dict in zip(result.sentences, annotation_dict["sentences"]):
            for note_obj, note_dict in zip(sent_obj.notes, sent_dict["notes"]):
                offsets, _errs = resolve_note_spans(note_obj, sent_obj.chinese)
                note_dict["char_spans"] = [[s, e] for s, e in offsets]
                en_offsets, _en_errs = resolve_english_spans(note_obj, sent_obj.english)
                note_dict["english_char_spans"] = [[s, e] for s, e in en_offsets]

        record_type = "chapter_title" if is_chapter_heading(para) else "paragraph"
        record = {
            "type": record_type,
            "paragraph_index": idx,
            "original_paragraph": para,
            "annotation": annotation_dict,
        }
        with open(output_jsonl, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        with open(glossary_json, "w", encoding="utf-8") as f:
            json.dump(glossary, f, ensure_ascii=False, indent=2)

        retry_note = f", retries={retries}" if retries else ""
        print(f"Done ({sent_count} sents{retry_note}, +{new_terms} new terms, {len(glossary)} total cached).")

    para_rate = (paragraphs_retried / len(target_indices)) * 100
    sent_rate = (total_retries / total_sentences) * 100 if total_sentences else 0.0
    print(
        f"Summary: {len(target_indices)} paragraphs ({total_sentences} sentences), "
        f"validation retries={total_retries} across {paragraphs_retried} paragraphs "
        f"({para_rate:.1f}% of paragraphs, {sent_rate:.1f}% per sentence)."
    )

if __name__ == "__main__":
    main()
