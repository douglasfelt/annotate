# Project Instructions for AI Agents

## Overview
This repository contains self-contained Python tools that analyze source data and build `.epub` books.

## Repository Layout
- `src/tools/generate.py` — Data processing / LLM analysis step (reads `.env` via `python-dotenv`).
- `src/tools/compare_runs.py` — Compares outputs across different runs.
- `src/tools/build_epub.py` — Assembles processed data into the final `.epub` file.
- `src/data/` — Input source data files (treat as read-only unless explicitly asked to modify).
- `src/generated/` — Generated intermediate artifacts and `.epub` outputs.

## Environment & Commands
- **Python runner:** Always run tools from the project root using `uv run src/tools/<script>.py` (never invoke bare `python` or `pip`).
- **Dependencies:** Managed via `uv` (`pyproject.toml` / `uv.lock`). Do not add new packages unless explicitly asked.
- **Secrets:** API keys live in `.env` at the project root and are loaded automatically by `generate.py` via `python-dotenv`. Never read, print, or inspect `.env` or environment variables.
- **API Cost Guardrail:** Because `src/tools/generate.py` makes live OpenAI API calls, do not run it against large/full datasets unless explicitly requested—prefer testing formatting tweaks with `build_epub.py` on existing data in `src/generated/` or a small subset first.

## Inspecting EPUB Output (Keep Context Small)
- `.epub` files in `src/generated/` are ZIP archives. Never read an entire `.epub` or dump full chapter files into the conversation.
- List archive structure:
  `unzip -l src/generated/<output>.epub`
- Inspect specific metadata, navigation, or styling:
  `unzip -p src/generated/<output>.epub OEBPS/content.opf`
  `unzip -p src/generated/<output>.epub OEBPS/styles.css`
- Check generated XHTML content by inspecting only the first 60–80 lines of one representative chapter:
  `unzip -p src/generated/<output>.epub OEBPS/<chapter>.xhtml | head -n 80`
- If `epubcheck` is installed, run `epubcheck src/generated/<output>.epub` after structural or metadata changes.

## Iteration & Git Hygiene
- Make focused, minimal edits to files in `src/tools/`.
- After editing `build_epub.py` or `compare_runs.py`, run the updated script via `uv run` and verify the output in `src/generated/` before concluding your turn.
- Never run `git commit` or modify `.gitignore` unless explicitly instructed.
