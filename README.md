# paper-data-extraction skill

A reusable `paper-data-extraction` skill template for agent environments, designed to extract structured data from academic PDF papers using an agent-driven pipeline.

## Repository Contents

- `skills/paper-data-extraction/SKILL.md` — skill definition and usage instructions
- `skills/paper-data-extraction/pipeline.py` — orchestrator with auto-venv setup, runs PDF → markdown conversion
- `skills/paper-data-extraction/paper_utils.py` — agent interface: state management, screening, extraction, CSV export, validation
- `skills/paper-data-extraction/pdf_to_markdown.py` — converts PDFs to table-aware markdown via pymupdf4llm
- `skills/paper-data-extraction/extraction_schema.json` — screening criteria, extraction fields, and validation rules
- `skills/paper-data-extraction/requirements.txt` — Python dependencies (pymupdf4llm, tqdm)

## What It Does

The pipeline processes a corpus of academic PDFs in four stages:

1. **Stage 1** — `pdf_to_markdown.py` converts PDFs to table-aware markdown, preserving genotype/frequency tables
2. **Stage 2** — The agent screens papers by reading markdown abstracts, judging INCLUDE/EXCLUDE/DUPLICATE
3. **Stage 3** — The agent extracts structured data (e.g., genotype counts) from full-text markdown
4. **Stage 4** — `build_csv()` and `validate_and_report()` produce a clean CSV with automatic sum-check validation

No external LLM API is required — **the agent IS the LLM**.

## Install as a Skill

Copy `skills/paper-data-extraction` into your skills directory (for example `~/.agents/skills/paper-data-extraction`).

## Usage

Place PDF papers in your project directory, then run:

```bash
python ~/.agents/skills/paper-data-extraction/pipeline.py /path/to/my-project
```

The agent then takes over via `paper_utils`:

```python
import sys
sys.path.insert(0, "~/.agents/skills/paper-data-extraction")
import paper_utils as pu
pu.init("/path/to/my-project")

# Screening
pu.get_pending_screening()   # → [(filename, verdict_or_None), ...]
pu.save_screening(fn, verdict, reason)

# Extraction
pu.get_pending_extraction()  # → [(filename, verdict), ...]
pu.save_extraction(fn, data)

# Export
pu.build_csv()
pu.validate_and_report()
```

See `skills/paper-data-extraction/SKILL.md` for full API documentation.

## License

This project is licensed under the MIT License. See `LICENSE` for details.
