# paper-data-extraction skill

A reusable, domain-agnostic `paper-data-extraction` skill template for agent environments: turn a corpus of academic PDFs into validated structure — for any topic, any data type.

## Repository Contents

- `skills/paper-data-extraction/SKILL.md` — skill definition and usage instructions
- `skills/paper-data-extraction/paper_utils.py` — agent interface: schema loading/validation, state management, screening, extraction, per-record-type CSV export, validation
- `skills/paper-data-extraction/pipeline.py` — orchestrator with auto-venv setup, runs PDF → markdown conversion
- `skills/paper-data-extraction/pdf_to_markdown.py` — converts PDFs to table-aware markdown via pymupdf4llm
- `skills/paper-data-extraction/schema.template.json` — blank task schema
- `skills/paper-data-extraction/examples/` — worked task schemas (`bdnf_val66met`, `ml_benchmark`)
- `skills/paper-data-extraction/requirements.txt` — Python dependencies (pymupdf4llm, tqdm)

## What It Does

Nothing about the extraction target is hard-coded. The agent writes a task `schema.json` in the user's project — screening criteria, record types with typed fields, validation rules — and the pipeline enforces it across four stages:

1. **Stage 0** — the agent derives `schema.json` from the user's topic and validates it (`pu.write_schema`)
2. **Stage 1** — `pdf_to_markdown.py` converts PDFs to table-aware markdown
3. **Stage 2** — the agent screens papers (INCLUDE/EXCLUDE/DUPLICATE), or skips this when `screening.enabled = false`
4. **Stage 3** — the agent emits one record per declared record type, each with `_evidence` provenance
5. **Stage 4** — `build_csv()` writes one CSV per record type plus a combined CSV; `validate_and_report()` checks types, required fields and `enum`/`range`/`regex`/`sum_check` rules

No external LLM API is required — **the agent IS the LLM**.

## Install as a Skill

```bash
npx skills add ./skills/paper-data-extraction           # project-level (or add -g for user-level)
```

Or copy `skills/paper-data-extraction` into your skills directory (for example `~/.agents/skills/paper-data-extraction`). Copy the directory **whole** — the scripts, `schema.template.json` and `examples/` are resolved by relative path at runtime. `SKILL.md` carries the `name`/`description` YAML frontmatter that skill installers require.

## Usage

Place PDF papers in your project directory, then run:

```bash
python ~/.agents/skills/paper-data-extraction/pipeline.py /path/to/my-project
```

The agent then works through the schema and the pipeline via `paper_utils`:

```python
import sys
sys.path.insert(0, "~/.agents/skills/paper-data-extraction")
import paper_utils as pu

# Step 0 — define the task (from the user's topic)
schema = pu.schema_template()
schema["task_description"] = "..."
schema["extraction"]["record_types"] = {"...": {"description": "...", "fields": {...}}}
pu.write_schema("/path/to/my-project/schema.json", schema)

pu.init("/path/to/my-project")
print(pu.get_extraction_spec())

# Screening
pu.get_pending_screening()    # [("paper.md", None), ...]
pu.save_screening(fn, "INCLUDE", "reports per-group counts in Table 2")

# Extraction
pu.get_pending_extraction()   # [("paper.md", "INCLUDE"), ...]
pu.save_extraction(fn, {"<record_type>": [{..., "_evidence": {"quote": "..."}}]})

# Export
pu.build_csv()                # → results/summary/csv/<record_type>.csv + extracted_data.csv
pu.validate_and_report()
```

See `skills/paper-data-extraction/SKILL.md` for the full API and schema reference.

## License

This project is licensed under the MIT License. See `LICENSE` for details.
