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
    chinese: str = Field(description="Clause or phrase segment split at natural punctuation (commas, semicolons, colons).")
    pinyin: str = Field(description="Hanyu Pinyin with tone marks and natural word spacing for this phrase.")


class NoteItem(BaseModel):
    term: str = Field(description="The Chinese character, word, particle, idiom, or cultural term explained.")
    pinyin: str = Field(description="Pinyin with tone marks for this specific usage.")
    english_anchor: str = Field(
        description=(
            "The exact English word or phrase in this sentence's 'english' translation that corresponds to 'term' "
            "(or a concise 1–5 word English gloss if the term is a grammatical particle omitted in English)."
        )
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
    chinese: str = Field(description="Complete original Chinese sentence.")
    phrases: List[PhraseChunk] = Field(
        description="The sentence broken into shorter clause/phrase chunks (split on punctuation like ，、；：) with matching pinyin for easier reading."
    )
    english: str = Field(description="Natural, literary English translation of the complete sentence.")
    notes: List[NoteItem] = Field(
        default_factory=list,
        description="Thorough notes for Western readers on classical grammar, archaic word senses, idioms, and Qing cultural context."
    )

class ParagraphAnnotation(BaseModel):
    sentences: List[SentenceAnnotation]

# --- System Prompt ---
SYSTEM_PROMPT = """You are an expert translator, sinologist, and annotator of Qing-dynasty semi-classical Chinese (wenyan mixed with vernacular), specializing in Shen Fu's 'Six Records of a Floating Life' (浮生六記).

For each paragraph provided:
1. Break the paragraph into complete sentences (ending at 。！？).
2. Split each sentence into shorter clause-level phrase chunks at internal punctuation (such as ，、；：) so long classical sentences are easy to follow. IMPORTANT: Preserve all original Chinese punctuation (commas, periods, quotation marks, etc.) attached to the end of the phrase chunk where it occurs—never strip punctuation.
3. Provide a fluent, faithful English translation of the full sentence.
   - NARRATIVE VOICE & PRONOUN CONSISTENCY: This work is an autobiographical first-person memoir narrated by Shen Fu (余 / 吾 = "I"). Pre-modern Chinese frequently omits subjects and pronouns across long stretches of text. Whenever a verb lacks an explicit subject and refers to the narrator (Shen Fu) or the narrator and his wife Yun (芸) together, consistently supply first-person pronouns ("I", "me", "my", "we", "us", "our"). NEVER drift into third-person ("he", "she", "they", "them") for actions performed by Shen Fu or the couple together unless the text explicitly shifts to describing third parties alone.
4. Provide thorough, informative notes for Western readers, classifying each note into exactly one of three categories:
   - "grammar": Classical pronouns on first appearance (e.g., 余 yú for 'I', 吾 wú, 君 jūn, 汝 rǔ), classical particles and function words (e.g., 之 zhī, 者 zhě, 也 yě, 矣 yǐ, 焉 yān, 哉 zāi, 而 ér, 以 yǐ, 其 qí), and classical syntactic patterns, explaining how they differ from modern Mandarin.
   - "vocabulary": Individual characters or words used in an older classical sense that differs from modern Mandarin, as well as four-character idioms (chengyu) and figurative expressions.
   - "cultural": Qing-dynasty social customs, historical context, Suzhou/regional geography, architecture/gardens, clothing, extended family relationships, and classical literary allusions.  Identify the author and dynasty of all referenced works.
  Also:
    - Always populate `english_anchor` with the exact English phrase from your translation that the note explains, and write the note so it reads smoothly alongside the English text.
    - Avoid comments in the notes about the author's intent in describing things a certain way; focus on the more general use of the term.
    - When explaining traditional dates (e.g. "Guǐwèi year of the Qiánlóng reign") always provide the Western equivalent date/year)


STYLE CONVENTIONS FOR ENGLISH TRANSLATIONS & NOTES:
- Pinyin orthography: Use standard Hanyu Pinyin with tone marks in pinyin fields and notes. Join syllables within multi-syllable words (e.g., "Yǐwèi", "Qiánlóng", "Sūzhōu") and capitalize proper nouns, personal names, place names, reign eras, and cyclical year names (e.g., "Yǐwèi year of the Qiánlóng reign").
- Quotation marks & literary titles: Always use typographic curly double quotes (“ ”) and curly single quotes/apostrophes (‘ ’)—never straight ASCII quotes (" or '). Format titles of books, poems, and plays in Title Case enclosed in curly double quotes (e.g., “Song of the Pipa” or “Romance of the Western Chamber”) rather than raw Chinese book-title brackets 《》 inside English prose.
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

    raw_title = titles[0][0] if titles else ""
    clean_title = re.sub(
        r"^The Project Gutenberg eBook of\s*", "", raw_title, flags=re.IGNORECASE
    ).strip()
    raw_author = creators[0][0] if creators else ""

    # Check title, publisher, rights, and opening paragraphs for Project Gutenberg attribution
    all_meta_text = " ".join(
        str(x[0]) for x in (titles + publishers + rights)
    ).lower()
    opening_paras = extract_chinese_paragraphs(epub_path)[:2]
    is_gutenberg = "gutenberg" in all_meta_text or any(
        "gutenberg" in p.lower() for p in opening_paras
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
    return {"type": "metadata", **meta.model_dump()}

TERMINAL_PUNCT = ("。", "！", "？", "」", "』", "…")

def split_long_paragraph(text: str, max_chars: int = 900) -> List[str]:
    """Fallback splitter only if a single real paragraph still exceeds max_chars."""
    if len(text) <= max_chars:
        return [text]
    sentences = re.findall(r"[^。！？]+[。！？]+[」』”’]*|[^。！？]+$", text)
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

    # Safety cap in case any single real paragraph is unusually long
    final_paragraphs = []
    for block in merged:
        if is_chapter_heading(block):
            final_paragraphs.append(block)
        else:
            final_paragraphs.extend(split_long_paragraph(block, max_chars=900))

    return final_paragraphs

def load_state() -> tuple[int, bool, List[dict]]:
    """Returns (completed_paragraph_count, has_metadata, glossary)."""
    completed_count = 0
    has_metadata = False

    if OUTPUT_JSONL.exists():
        with open(OUTPUT_JSONL, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                if rec.get("type") == "metadata":
                    has_metadata = True
                else:
                    completed_count += 1

    glossary = []
    if GLOSSARY_JSON.exists():
        with open(GLOSSARY_JSON, "r", encoding="utf-8") as f:
            glossary = json.load(f)

    return completed_count, has_metadata, glossary

def format_glossary(glossary: List[dict]) -> str:
    """Formats the running glossary in append-only order to maximize OpenAI prompt caching."""
    if not glossary:
        return "None yet (this is the start of the text)."
    return "\n".join(
        f"- {entry['term']} ({entry['pinyin']}): {entry['meaning']}"
        for entry in glossary
    )

def annotate_paragraph(
    paragraph: str,
    prev_paragraph: str,
    glossary: List[dict],
    reasoning_effort: str,
) -> ParagraphAnnotation:
    """Calls gpt-6-luna with Structured Outputs and the running glossary."""
    glossary_block = format_glossary(glossary)

    heading_note = (
        " (CHAPTER HEADING — omit translating 卷 as Volume/Book and render 第X卷 as 'One:', 'Two:', etc.; do not enclose the translated title or subtitle in quotation marks, and omit any trailing period)"
        if is_chapter_heading(paragraph)
        else ""
    )

    user_prompt = f"""### ALREADY EXPLAINED TERMS (DO NOT REPEAT SAME MEANING)
{glossary_block}

### PREVIOUS PARAGRAPH (FOR CONTEXT ONLY — DO NOT TRANSLATE)
{prev_paragraph if prev_paragraph else "[Start of book]"}

### CURRENT PARAGRAPH TO ANNOTATE{heading_note}
{paragraph}"""

    response = client.beta.chat.completions.parse(
        model=MODEL,
        reasoning_effort=reasoning_effort,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        response_format=ParagraphAnnotation,
    )
    return response.choices[0].message.parsed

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
    args = parser.parse_args()

    if not EPUB_PATH.exists():
        raise FileNotFoundError(f"EPUB not found at {EPUB_PATH}. Update EPUB_PATH in generate.py.")

    paragraphs = extract_chinese_paragraphs(EPUB_PATH)
    print(f"Extracted {len(paragraphs)} Chinese paragraphs from {EPUB_PATH.name}.")

    start_idx, has_metadata, glossary = load_state()

    if args.metadata_only:
        meta_record = generate_book_metadata(EPUB_PATH, args.reasoning)
        print(json.dumps(meta_record, ensure_ascii=False))
        if OUTPUT_JSONL.exists() and not has_metadata:
            existing = OUTPUT_JSONL.read_text(encoding="utf-8")
            OUTPUT_JSONL.write_text(
                json.dumps(meta_record, ensure_ascii=False) + "\n" + existing,
                encoding="utf-8",
            )
            print(f"Prepended metadata record to {OUTPUT_JSONL.name}.")
        elif not OUTPUT_JSONL.exists():
            OUTPUT_JSONL.write_text(
                json.dumps(meta_record, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(f"Wrote metadata record to new {OUTPUT_JSONL.name}.")
        return

    if not has_metadata:
        meta_record = generate_book_metadata(EPUB_PATH, args.reasoning)
        with open(OUTPUT_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(meta_record, ensure_ascii=False) + "\n")
        print(f"Saved metadata: {meta_record['title_zh']} / {meta_record['title_en']}")

    seen_keys = {(g["term"], g["pinyin"], g["meaning"]) for g in glossary}

    if start_idx > 0:
        print(f"Resuming from paragraph {start_idx + 1} with {len(glossary)} cached terms...")

    end_idx = len(paragraphs) if args.limit is None else min(len(paragraphs), start_idx + args.limit)

    if start_idx >= end_idx:
        print("Nothing new to process (all paragraphs already annotated or --limit 0).")
        return

    for idx in range(start_idx, end_idx):
        para = paragraphs[idx]
        prev_para = paragraphs[idx - 1] if idx > 0 else ""

        print(
            f"[{idx + 1}/{len(paragraphs)}] Annotating ({len(para)} chars, reasoning={args.reasoning})...",
            end=" ",
            flush=True,
        )

        for attempt in range(3):
            try:
                result = annotate_paragraph(para, prev_para, glossary, args.reasoning)
                break
            except Exception as e:
                if attempt == 2:
                    raise
                print(f"\n  Retrying after error: {e}")
                time.sleep(2 ** attempt)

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

        record_type = "chapter_title" if is_chapter_heading(para) else "paragraph"
        record = {
            "type": record_type,
            "paragraph_index": idx,
            "original_paragraph": para,
            "annotation": result.model_dump(),
        }
        with open(OUTPUT_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        with open(GLOSSARY_JSON, "w", encoding="utf-8") as f:
            json.dump(glossary, f, ensure_ascii=False, indent=2)

        print(f"Done (+{new_terms} new terms, {len(glossary)} total cached).")

if __name__ == "__main__":
    main()
