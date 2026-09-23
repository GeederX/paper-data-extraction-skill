"""
PaperDataExtraction Pipeline

Runs Stage 1 (PDF → table-aware markdown conversion), then provides
instructions for the agent to complete screening and extraction.

Auto-creates a venv and installs dependencies if missing.
The agent IS the LLM — no external API calls needed for Stages 2-4.

Usage:
    python pipeline.py /path/to/project
"""

import sys
import subprocess
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
VENV_DIR = SCRIPT_DIR / ".venv"
VENV_PYTHON = VENV_DIR / "bin" / "python"
if not VENV_PYTHON.exists():
    VENV_PYTHON = VENV_DIR / "Scripts" / "python.exe"


def ensure_venv():
    if VENV_PYTHON.exists():
        return True

    print("[Setup] Creating virtual environment...")
    r = subprocess.run(
        [sys.executable, "-m", "venv", str(VENV_DIR)],
        cwd=str(SCRIPT_DIR),
    )
    if r.returncode != 0:
        print("[FAILED] Could not create venv")
        return False

    print("[Setup] Installing dependencies (pymupdf4llm, tqdm)...")
    r = subprocess.run(
        [str(VENV_PYTHON), "-m", "pip", "install", "-r", "requirements.txt", "-q"],
        cwd=str(SCRIPT_DIR),
    )
    if r.returncode != 0:
        print("[FAILED] Could not install dependencies")
        return False

    print("[Setup] Environment ready.\n")
    return True


def run_stage1(workdir: Path):
    if not ensure_venv():
        return False

    print("=" * 60)
    print("  Stage 1: PDF → Markdown (Table-Aware)")
    print("=" * 60)
    python_exe = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
    r = subprocess.run(
        [python_exe, str(SCRIPT_DIR / "pdf_to_markdown.py"), str(workdir)],
        cwd=str(SCRIPT_DIR),
    )
    if r.returncode != 0:
        print(f"\n[FAILED] Stage 1 exited with code {r.returncode}")
        return False
    return True


def print_instructions(workdir: Path):
    schema_file = workdir / "schema.json"
    if schema_file.exists():
        schema_line = f"  Schema:            {schema_file}"
    else:
        schema_line = (
            f"  Schema:            MISSING — write {schema_file} before screening/extraction\n"
            f"                     template: {SCRIPT_DIR / 'schema.template.json'}\n"
            f"                     examples: {SCRIPT_DIR / 'examples'}"
        )

    print(f"""
======================================================================
  Stage 1 Complete! Markdown files are in {workdir}/markdown/
{schema_line}

  Next: the agent performs Stage 2 (Screening) and Stage 3 (Extraction).
  No external API key needed — the agent IS the LLM.

  For agent use, import paper_utils from the skill directory:
    import sys
    sys.path.insert(0, "{SCRIPT_DIR}")
    import paper_utils as pu
    pu.init("{workdir}")

  Key functions:
    pu.get_extraction_spec()        → record types, fields and rules as prompt text
    pu.schema_template()            → blank schema to fill in from the user's topic
    pu.write_schema(path, schema)   → validate + write a task schema
    pu.get_pending_screening()      → [(filename, verdict_or_None), ...] ([] if disabled)
    pu.save_screening(fn, verdict, reason)
    pu.get_pending_extraction()     → [(filename, verdict_or_None), ...]
    pu.save_extraction(fn, data)    → data = {{"<record_type>": [{{...}}, ...]}} or [{{...}}]
    pu.build_csv()                  → one CSV per record type + combined CSV
    pu.validate_and_report()        → schema/type/rule validation report
    pu.markdown_path(fn)            → returns Path to markdown file

  Workflow:
    1. Write task schema.json (from the user's topic + the template/examples)
    2. pu.get_pending_screening() to see which papers still need screening
    3. Read the markdown head, judge INCLUDE/EXCLUDE/DUPLICATE against the criteria
    4. pu.save_screening(filename, verdict, reason)
    5. (Use subagents for parallelization across papers)
    6. pu.get_pending_extraction() for papers needing extraction
    7. Read the full markdown, extract records per record type, attach _evidence
    8. pu.save_extraction(filename, records)
    9. (Use subagents for parallelization)
    10. pu.build_csv() and pu.validate_and_report()
    11. Per-type CSVs: {workdir}/results/summary/csv/, combined: {workdir}/results/summary/extracted_data.csv
======================================================================""")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python pipeline.py <workdir>")
        print("  workdir — project directory containing papers/ and schema.json")
        sys.exit(1)

    workdir = Path(sys.argv[1]).resolve()
    if not (workdir / "papers").is_dir():
        print(f"[ERROR] papers/ directory not found in {workdir}")
        sys.exit(1)

    print("=" * 60)
    print("  PaperDataExtraction — Agent-Driven Pipeline")
    print("=" * 60)
    print(f"  Working directory: {workdir}\n")

    if not run_stage1(workdir):
        sys.exit(1)

    print_instructions(workdir)
