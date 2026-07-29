# Paper Data Extraction

Extract structured data from academic papers using an agent-driven pipeline. The agent reads markdown files (converted from PDFs with table-aware conversion) and performs screening and data extraction directly — no external LLM API required.

## When to use

- Systematic reviews and meta-analyses that need structured data from many papers
- Extracting genotype/frequency/measurement tables from PDF papers into CSV
- Any task requiring structured data extraction from a corpus of academic PDFs

## Skill vs. working directory

The skill itself (scripts, schema) can live anywhere (e.g. `~/.agents/skills/paper-data-extraction/`). All data — PDFs, converted markdown, screening results, extractions, CSV — goes into a **user's working directory**.

Expected working directory layout:
```
my-project/
├── papers/           # PDF files to process (user provides)
├── markdown/         # Created by Stage 1
└── results/          # Created during Stages 2-4
    ├── screening/
    ├── extractions/
    └── summary/      # extracted_data.csv, all_extractions.json, etc.
```

## Setup (first run)

The skill does **not** bundle a Python environment. On first run, the pipeline auto-creates one inside the skill directory:

```bash
python ~/.agents/skills/paper-data-extraction/pipeline.py /path/to/my-project
```

If you prefer to set up manually:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Dependencies (in `requirements.txt`): `pymupdf4llm`, `tqdm` — no OpenAI key or external API needed.

## Workflow

1. Place PDF papers in your project's `papers/` directory
2. Run `python pipeline.py /path/to/project` — this creates the venv (if missing) and converts PDFs → markdown into `markdown/`
3. Agent takes over:
   ```python
   import sys
   sys.path.insert(0, "<skill-directory>")
   import paper_utils as pu
   pu.init("/path/to/project")
   ```
   - Call `pu.get_pending_screening()` → returns unscreened papers
   - For each paper, read the markdown, judge INCLUDE/EXCLUDE/DUPLICATE
   - Call `pu.save_screening(filename, verdict, reason)`
   - Call `pu.get_pending_extraction()` → returns INCLUDED papers needing extraction
   - For each paper, read full markdown, extract structured data
   - Call `pu.save_extraction(filename, records)`
   - Call `pu.build_csv()` and `pu.validate_and_report()`

## Key files

| File | Purpose |
|------|---------|
| `extraction_schema.json` | Screening criteria, extraction fields (16 fields), validation rules |
| `pdf_to_markdown.py` | Stage 1: PDF → table-aware markdown conversion |
| `pipeline.py` | Orchestrator with auto-venv setup |
| `paper_utils.py` | Agent interface: state management, CSV export, validation |
| `requirements.txt` | Python dependencies |

## paper_utils.py API

```python
import paper_utils as pu

# Initialization (MUST call first)
pu.init("/path/to/project")

# Screening
pu.get_pending_screening()          # → [(filename, verdict_or_None), ...]
pu.save_screening(fn, verdict, reason)
pu.get_screening_stats()            # → {total, screened, pending, included, excluded}

# Extraction
pu.get_pending_extraction()         # → [(filename, verdict), ...]
pu.save_extraction(fn, data)        # data = [{field: value, ...}, ...]
pu.get_all_extracted()              # → {filename: record_count}

# Output
pu.build_csv()                      # → CSV file path
pu.validate_and_report()            # → validation report dict
pu.get_pipeline_status()            # → full status snapshot
pu.markdown_path(fn)                # → Path to markdown file
```

## Extraction schema format

Defined in `extraction_schema.json`:
```json
{
  "screening": { "criteria": "..." },
  "extraction": { "prompt": "...", "output_schema": {...} },
  "validation": { "rules": [...] }
}
```

Modify `extraction_schema.json` to fit your domain before processing.

## Parallel processing with subagents

For many papers (50+), use Task subagents in batches of ~10:
```
Task: "Read markdowns in batch X, screen each, call pu.save_screening() for each"
Task: "Read markdowns in batch X, extract data, call pu.save_extraction() for each"
```
