---
name: paper-data-extraction
description: "Extract structured data from a corpus of academic PDF papers with an agent-driven, schema-driven pipeline. Use this skill whenever the user wants to screen papers and pull data out of many PDFs into CSV/JSON — systematic reviews, meta-analyses, evidence tables, benchmark comparisons, collecting measurements/results/tables from a paper collection, building a dataset from literature, or extracting values from a folder of PDFs. Also triggers on 论文数据提取, 文献数据抽取, 批量提取论文数据, 系统综述数据提取, 论文表格转CSV. Works for any topic and any data type — the task schema (screening criteria, record types, fields, validation rules) is generated per project, not fixed by the skill."
---

# Paper Data Extraction

Extract **any** structured data from a corpus of academic PDFs using an agent-driven pipeline. Nothing about the extraction target is baked into the skill: you (the agent) read the user's topic, write a task `schema.json` that declares the screening criteria, the record types and fields, and the validation rules — then the pipeline enforces, validates, and exports exactly that. The agent IS the LLM; no external API key is needed.

## When to use

- Systematic reviews, meta-analyses, evidence tables, benchmark comparisons — any task that turns many PDFs into rows.
- Multi-type corpora: one schema can declare several independent record types (e.g. one record per measured value *and* one record per experimental setup).
- Both "screen the corpus first" and "the corpus is already on-topic, extract everything" workflows.

## Skill vs. working directory

The skill (scripts, template, examples) can live anywhere (e.g. `~/.agents/skills/paper-data-extraction/`). All data — schema, PDFs, markdown, results — lives in the **user's working directory**:

```
my-project/
├── schema.json        # Task definition — YOU write this first (Step 0)
├── papers/            # PDF files to process (user provides)
├── markdown/          # Created by Stage 1
└── results/           # Created during Stages 2-4
    ├── screening/     # screening_summary.json
    ├── extractions/   # one JSON per paper
    └── summary/       # csv/<record_type>.csv, extracted_data.csv, validation_report.json
```

## Step 0 — Write the task schema (do this before anything else)

Derive the schema from the user's request; do **not** ask the user to hand-edit JSON unless they want to. Procedure:

1. Read `schema.template.json` (blank skeleton) and `examples/*.schema.json` (worked examples: `bdnf_val66met` = single record type + sum checks; `ml_benchmark` = two record types + screening disabled).
2. Skim 2-3 papers in `papers/` (or their markdown after Stage 1) to see how the data is actually reported — that decides the record types.
3. Decide the **record types** first. A record type is one row in one output table. Split whenever the data is many-valued or repeats at a different granularity (one paper → many measurements, many setups, many populations). One record per reported unit, never a nested structure.
4. Fill in fields with real types (`string`/`integer`/`number`/`boolean`), `required` only where a missing value makes the record useless, and units where applicable.
5. Add validation rules that could catch a transcription error (`sum_check` on parts→total, `range`, `enum`, `regex`).
6. Write and validate it in one call: `pu.write_schema("<project>/schema.json", schema)` — raises with a precise list of problems if malformed.

```python
import sys
sys.path.insert(0, "<skill-directory>")
import paper_utils as pu

schema = pu.schema_template()          # start from the blank template
schema["task_name"] = "Photocatalyst activity comparison"
schema["task_description"] = "..."
schema["screening"]["enabled"] = False  # corpus is already on-topic
schema["extraction"]["record_types"] = {"activity_measurement": {"description": "...", "fields": {...}}}
pu.write_schema("/path/to/project/schema.json", schema)

pu.init("/path/to/project")            # loads and validates that schema
print(pu.get_extraction_spec())        # the exact contract to extract against
```

If the user's request is ambiguous about what to extract (which quantities, which unit, how to split rows), ask them — one question at a time, concretely, before writing the schema.

## Step 1 — Convert PDFs to markdown

```bash
python ~/.agents/skills/paper-data-extraction/pipeline.py /path/to/project
```

Creates the skill venv on first run (deps: `pymupdf4llm`, `tqdm`), then converts every `papers/*.pdf` to table-aware markdown in `markdown/`. Already-converted files are skipped, so it is safe to re-run. The run prints a reminder if `schema.json` is still missing.

## Step 2 — Screening (skippable)

Enabled by default; set `screening.enabled = false` in the schema when the corpus is already known to be on-topic.

```python
pu.get_pending_screening()             # [("paper1.md", None), ...]; [] when disabled
pu.get_screening_criteria()            # the criteria text from the schema
pu.save_screening("paper1.md", "INCLUDE", "Table 2 reports per-group counts")
pu.get_screening_stats()               # {"enabled": True, "total": 3, "screened": 1, ...}
```

- Read the head of the markdown (title, abstract, methods) — enough to decide, not the whole file.
- Verdict vocabulary is fixed: `INCLUDE`, `EXCLUDE`, `DUPLICATE`. `reason` must be non-empty.
- `DUPLICATE` = same population/sample as another paper in the corpus; name the paper in the reason.
- With screening disabled, `get_pending_extraction()` returns every markdown file instead.

## Step 3 — Extraction

Work one paper at a time, save immediately:

```python
pu.get_pending_extraction()            # [("paper1.md", "INCLUDE"), ...]
pu.get_extraction_spec()               # record types, fields, units, rules — the contract
pu.markdown_path("paper1.md")          # Path to read

pu.save_extraction("paper1.md", {
    "activity_measurement": [
        {"catalyst": "TiO2", "rate": 12.4, "unit": "umol/h",
         "_evidence": {"quote": "12.4 umol h-1", "location": "Table 3", "page": 7}},
    ],
})
# or a flat list, with screening disabled and a single record type:
pu.save_extraction("paper1.md", [{"_record_type": "activity_measurement", "rate": 12.4, ...}])
pu.save_extraction("paper1.md", {"setup": [...]}, merge=True)   # add a type, keep the rest
```

- Read the **full** markdown; the data is usually in tables, but also check figure captions, abstract and supplementary sections.
- `null` for anything the paper does not report — never `0`, never `"N/A"`.
- Preserve the paper's own notation for labels (genotype names, catalyst names, metric names) and put derived normalization in a separate string field if needed.
- `_evidence` is required when `extraction.provenance` is true: verbatim quote + table/section + page. Without it a reviewer cannot check the row.
- A paper with no extractable data gets an error record instead of invented values: `pu.save_extraction("paper1.md", [{"_error": "reports only allele frequencies, no counts"}])`.
- Saving the same paper again replaces its file unless `merge=True`. Unknown record types, non-object records, and (with multiple declared types) records without `_record_type` raise immediately.

## Step 4 — Export and validate

```python
paths = pu.build_csv()                 # {"activity_measurement": Path, ..., "combined": Path}
report = pu.validate_and_report()      # writes results/summary/validation_report.json
```

- One CSV per record type at `results/summary/csv/<record_type>.csv`, plus a combined `results/summary/extracted_data.csv` (with a `record_type` column). Columns = `source_file`, declared fields in schema order, any undeclared keys the extractor produced, `evidence_*` when provenance is on, then `validation_errors`.
- Booleans export as `true`/`false`, missing values as empty cells, UTF-8 BOM so Excel opens it correctly.
- `validate_and_report()` catches: missing required fields, values whose JSON type contradicts the field type, undeclared fields, missing `_evidence.quote`, and every `enum`/`range`/`regex`/`sum_check` violation. Fix the flagged records (re-extract and re-save), then re-run.
- Clean run = zero `validation_issues` and every paper either extracted or stored as an error record.

## paper_utils.py API

```python
pu.init(workdir, schema_path=None)     # load project dir + schema (validates it)
pu.load_schema(path=None)              # re-read after editing schema.json
pu.check_schema(schema)                # → list of problems ([] = valid)
pu.schema_template()                   # blank schema dict
pu.write_schema(path, schema)          # validate + write (+ reload if active)
pu.get_task()                          # {"name": ..., "description": ...}
pu.get_extraction_spec()               # full extraction contract as prompt text
pu.get_record_types()                  # {name: spec}
pu.get_record_fields(record_type)      # normalized [{name, type, required, unit, description}]
pu.get_validation_rules()              # raw rule list
pu.screening_enabled() / pu.get_screening_criteria()
pu.get_pending_screening() / pu.save_screening(fn, verdict, reason) / pu.get_screening_stats()
pu.get_pending_extraction() / pu.save_extraction(fn, data, merge=False) / pu.load_extraction(fn)
pu.get_all_extracted()                 # {extraction file: {record type: count}}
pu.load_all_extractions()              # flat list of every record
pu.validate_record(record)             # → list of issues for one record
pu.validate_and_report()               # → report dict
pu.build_csv()                         # → {record type: Path, "combined": Path}
pu.list_markdown_files() / pu.markdown_path(fn) / pu.extraction_path(fn)
pu.get_pipeline_status()               # full status snapshot
```

## Schema reference

```json
{
  "task_name": "short label",
  "task_description": "what to extract, from which papers, for what purpose",

  "screening": { "enabled": true, "criteria": ["INCLUDE only if ...", "EXCLUDE if ..."] },

  "extraction": {
    "provenance": true,
    "instructions": ["domain hints for the extractor"],
    "record_types": {
      "<type_name>": {
        "description": "what one record of this type is",
        "fields": {
          "<field_name>": {
            "type": "string|integer|number|boolean",
            "required": false,
            "unit": "umol/h",
            "description": "how to fill it"
          }
        }
      }
    }
  },

  "validation": {
    "rules": [
      {"type": "enum", "field": "split", "allowed": ["dev", "test"], "record_type": "optional_scope"},
      {"type": "range", "field": "value", "min": 0, "max": 100},
      {"type": "regex", "field": "snp_id", "pattern": "^rs\\d+$"},
      {"type": "sum_check", "fields": ["train_size", "dev_size"], "total_field": "total_size", "tolerance": 0}
    ]
  }
}
```

Rules: field names and record type names must match `^[A-Za-z][A-Za-z0-9_]*$`; a field spec may be a bare string instead of an object (shorthand for `description`); prose values (`criteria`, `instructions`, `description`) accept either a string or a list of lines; `record_type` on a rule scopes it, omitting it applies the rule wherever the field exists; `sum_check` needs ≥2 `fields` whose values must all be numeric for the check to run. All of this is enforced by `check_schema()` before anything runs.

## Parallel processing with subagents

For 30+ papers, fan out with Task subagents — one paper per subagent, or batches of ~10:

```
Task: "Read <project>/markdown/<batch>. Screen each paper against pu.get_screening_criteria();
       call pu.save_screening() per paper. Return a one-line summary per paper."
Task: "Read <project>/markdown/<paper>. Extract per pu.get_extraction_spec();
       call pu.save_extraction(<paper>, {...}) with _evidence for every record."
```

Each save is one small JSON write, so subagents never conflict. Re-run `pu.get_pending_extraction()` to confirm nothing is left, then export.
