import argparse
import html
import json
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Annotation Comparison: {left_label} vs {right_label}</title>
<style>
  body {{ font-family: system-ui, Georgia, serif; line-height: 1.55; color: #1a1a1a; background: #f6f7f9; margin: 0; padding: 1.5rem 2rem; }}
  h1 {{ margin-top: 0; font-size: 1.5rem; }}
  .summary-bar {{ display: flex; gap: 1.5rem; background: #fff; border: 1px solid #d0d7de; border-radius: 8px; padding: 1rem 1.25rem; margin-bottom: 1.5rem; }}
  .summary-card {{ flex: 1; }}
  .summary-card h3 {{ margin: 0 0 0.4rem 0; font-size: 1rem; color: #0969da; }}
  .para-card {{ background: #fff; border: 1px solid #d0d7de; border-radius: 8px; margin-bottom: 1.75rem; overflow: hidden; }}
  .para-header {{ background: #eef2f6; padding: 0.6rem 1rem; font-weight: 600; border-bottom: 1px solid #d0d7de; display: flex; justify-content: space-between; }}
  .zh-source {{ padding: 0.85rem 1rem; font-size: 1.15rem; font-family: "Noto Serif CJK SC", serif; background: #fcfcfd; border-bottom: 1px solid #e5e8ec; }}
  .grid-2col {{ display: grid; grid-template-columns: 1fr 1fr; border-bottom: 1px solid #e5e8ec; }}
  .col {{ padding: 0.85rem 1rem; }}
  .col:first-child {{ border-right: 1px solid #e5e8ec; }}
  .col-label {{ font-size: 0.75rem; text-transform: uppercase; color: #57606a; font-weight: 700; margin-bottom: 0.4rem; }}
  .pronoun-warn {{ background: #fff3cd; border-bottom: 2px solid #d97706; padding: 0 2px; font-weight: 600; }}
  .phrases-list {{ font-size: 0.88rem; color: #444; margin-top: 0.6rem; padding-top: 0.5rem; border-top: 1px dashed #ddd; }}
  .notes-table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
  .notes-table th {{ background: #f6f8fa; font-size: 0.78rem; text-transform: uppercase; color: #57606a; text-align: left; padding: 0.45rem 1rem; border-bottom: 1px solid #d0d7de; }}
  .notes-table td {{ vertical-align: top; padding: 0.65rem 1rem; border-bottom: 1px solid #eaeef2; font-size: 0.92rem; }}
  .notes-table td:first-child {{ border-right: 1px solid #eaeef2; }}
  .only-left td:first-child {{ background: #f0f9ff; }}
  .only-right td:last-child {{ background: #f0fdf4; }}
  .empty-cell {{ color: #999; font-style: italic; }}
  .badge {{ display: inline-block; font-size: 0.72rem; padding: 1px 6px; border-radius: 10px; font-weight: 600; margin-left: 4px; }}
  .badge-grammar {{ background: #ddf4ff; color: #0969da; }}
  .badge-vocabulary {{ background: #fbefff; color: #8250df; }}
  .badge-cultural {{ background: #dafbe1; color: #1a7f37; }}
  .note-term {{ font-size: 1.05rem; font-weight: 700; }}
  .note-meta {{ color: #57606a; font-size: 0.85rem; margin-bottom: 0.25rem; }}
</style>
</head>
<body>
  <h1>Annotation Run Comparison: {left_label} vs. {right_label}</h1>
  {summary_html}
  {body_html}
</body>
</html>
"""

def load_paragraphs(path: Path) -> List[dict]:
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rec = json.loads(line)
                if rec.get("type") != "metadata":
                    records.append(rec)
    return records

def highlight_pronouns(text: str) -> str:
    escaped = html.escape(text)
    return re.sub(
        r"\b(they|them|their|theirs|themselves)\b",
        r'<span class="pronoun-warn">\1</span>',
        escaped,
        flags=re.IGNORECASE,
    )

def collect_notes(rec: dict) -> List[dict]:
    return [
        n
        for sent in rec["annotation"].get("sentences", [])
        for n in sent.get("notes", [])
    ]

def format_note_cell(n: dict | None) -> str:
    if not n:
        return '<span class="empty-cell">— Not annotated in this run —</span>'
    term = html.escape(n.get("term", ""))
    py = html.escape(n.get("pinyin", ""))
    cat = html.escape(n.get("category", "note"))
    anchor = html.escape(n.get("english_anchor") or "—")
    meaning = html.escape(n.get("meaning") or "—")
    body = html.escape(n.get("note", ""))

    en_spans = n.get("english_spans")
    if en_spans is not None:
        en_spans_str = "[" + ", ".join(f"'{s}'" for s in en_spans) + "]"
        en_spans_html = f'<div class="note-meta"><strong>EN Spans:</strong> {html.escape(en_spans_str)}</div>'
    else:
        en_spans_html = ""

    zh_spans = n.get("source_spans")
    if zh_spans is not None:
        zh_spans_str = "[" + ", ".join(f"'{s}'" for s in zh_spans) + "]"
        zh_spans_html = f'<div class="note-meta"><strong>ZH Spans:</strong> {html.escape(zh_spans_str)}</div>'
    else:
        zh_spans_html = ""

    return (
        f'<div><span class="note-term">{term}</span> ({py}) '
        f'<span class="badge badge-{cat}">{cat}</span></div>'
        f'{zh_spans_html}'
        f'<div class="note-meta"><strong>Anchor:</strong> “{anchor}”</div>'
        f'{en_spans_html}'
        f'<div class="note-meta"><strong>Gloss:</strong> <em>{meaning}</em></div>'
        f"<div>{body}</div>"
    )

def align_notes(left_notes: List[dict], right_notes: List[dict]) -> List[Tuple[dict | None, dict | None]]:
    right_by_term: Dict[str, List[dict]] = {}
    for rn in right_notes:
        right_by_term.setdefault(rn.get("term", ""), []).append(rn)

    rows: List[Tuple[dict | None, dict | None]] = []
    used_right_ids = set()

    for ln in left_notes:
        matches = right_by_term.get(ln.get("term", ""), [])
        matched = next((m for m in matches if id(m) not in used_right_ids), None)
        if matched is not None:
            used_right_ids.add(id(matched))
        rows.append((ln, matched))

    for rn in right_notes:
        if id(rn) not in used_right_ids:
            rows.append((None, rn))
    return rows

def build_summary(left_label: str, right_label: str, left_recs: List[dict], right_recs: List[dict]) -> str:
    def stats(recs: List[dict]) -> Tuple[int, Counter]:
        c = Counter()
        total = 0
        for r in recs:
            for n in collect_notes(r):
                total += 1
                c[n.get("category", "other")] += 1
        return total, c

    l_tot, l_cat = stats(left_recs)
    r_tot, r_cat = stats(right_recs)
    return (
        f'<div class="summary-bar">'
        f'<div class="summary-card"><h3>{html.escape(left_label)} ({len(left_recs)} paras)</h3>'
        f'<div>Total Notes: <strong>{l_tot}</strong> — Grammar: {l_cat["grammar"]} | Vocabulary: {l_cat["vocabulary"]} | Cultural: {l_cat["cultural"]}</div></div>'
        f'<div class="summary-card"><h3>{html.escape(right_label)} ({len(right_recs)} paras)</h3>'
        f'<div>Total Notes: <strong>{r_tot}</strong> — Grammar: {r_cat["grammar"]} | Vocabulary: {r_cat["vocabulary"]} | Cultural: {r_cat["cultural"]}</div></div>'
        f'</div>'
    )

def build_paragraph_card(idx: int, lr: dict, rr: dict, left_label: str, right_label: str) -> str:
    zh_orig = html.escape(lr["original_paragraph"])
    l_en = " ".join(s["english"] for s in lr["annotation"].get("sentences", []))
    r_en = " ".join(s["english"] for s in rr["annotation"].get("sentences", []))

    l_phrases = " / ".join(ph["chinese"] for s in lr["annotation"].get("sentences", []) for ph in s.get("phrases", []))
    r_phrases = " / ".join(ph["chinese"] for s in rr["annotation"].get("sentences", []) for ph in s.get("phrases", []))

    l_notes = collect_notes(lr)
    r_notes = collect_notes(rr)
    aligned = align_notes(l_notes, r_notes)

    note_rows = []
    for ln, rn in aligned:
        row_cls = "only-left" if (ln and not rn) else ("only-right" if (rn and not ln) else "")
        note_rows.append(f'<tr class="{row_cls}"><td>{format_note_cell(ln)}</td><td>{format_note_cell(rn)}</td></tr>')

    if note_rows:
        notes_html = (
            f'<table class="notes-table"><thead><tr>'
            f'<th>{html.escape(left_label)} Notes ({len(l_notes)})</th>'
            f'<th>{html.escape(right_label)} Notes ({len(r_notes)})</th>'
            f'</tr></thead><tbody>{"".join(note_rows)}</tbody></table>'
        )
    else:
        notes_html = '<div style="padding:0.75rem 1rem; color:#666; font-style:italic;">No notes generated.</div>'

    return (
        f'<div class="para-card">'
        f'<div class="para-header"><span>Paragraph {idx}</span><span>{len(lr["original_paragraph"])} chars</span></div>'
        f'<div class="zh-source">{zh_orig}</div>'
        f'<div class="grid-2col">'
        f'<div class="col"><div class="col-label">{html.escape(left_label)} Translation</div><div>{highlight_pronouns(l_en)}</div>'
        f'<div class="phrases-list"><strong>Phrase breaks:</strong> {html.escape(l_phrases)}</div></div>'
        f'<div class="col"><div class="col-label">{html.escape(right_label)} Translation</div><div>{highlight_pronouns(r_en)}</div>'
        f'<div class="phrases-list"><strong>Phrase breaks:</strong> {html.escape(r_phrases)}</div></div>'
        f'</div>{notes_html}</div>'
    )

def main():
    parser = argparse.ArgumentParser(description="Side-by-side HTML comparison of two annotation JSONL files.")
    parser.add_argument("left", type=Path, help="First JSONL file (e.g., test_medium.jsonl)")
    parser.add_argument("right", type=Path, help="Second JSONL file (e.g., test_high.jsonl)")
    parser.add_argument("--left-label", default="Medium Reasoning")
    parser.add_argument("--right-label", default="High Reasoning")
    parser.add_argument("-o", "--output", type=Path, default=Path("comparison.html"))
    args = parser.parse_args()

    left_recs = load_paragraphs(args.left)
    right_recs = load_paragraphs(args.right)
    count = min(len(left_recs), len(right_recs))

    cards = [build_paragraph_card(i, left_recs[i], right_recs[i], args.left_label, args.right_label) for i in range(count)]
    summary_html = build_summary(args.left_label, args.right_label, left_recs[:count], right_recs[:count])

    full_html = HTML_TEMPLATE.format(
        left_label=html.escape(args.left_label),
        right_label=html.escape(args.right_label),
        summary_html=summary_html,
        body_html="\n".join(cards),
    )
    args.output.write_text(full_html, encoding="utf-8")
    print(f"Wrote comparison of {count} paragraphs to {args.output}")

if __name__ == "__main__":
    main()
