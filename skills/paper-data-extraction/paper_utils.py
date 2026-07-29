"""
Paper Utilities — Agent Interface

State management, CSV export, and validation helpers for the paper data extraction pipeline.

The agent IS the LLM — it reads markdown files directly and uses these utilities
to track progress, save results, and build the final CSV.

Setup (call once before any other function):
    import paper_utils as pu
    pu.init("/path/to/user/project")

Usage:
    # Stage 2 — Screening
    pending = pu.get_pending_screening()   # [("paper1.md", None), ...]
    pu.save_screening("paper1.md", "INCLUDE", "Contains genotype data in Table 2")

    # Stage 3 — Extraction
    pending = pu.get_pending_extraction()  # [("paper1.md", None), ...]
    pu.save_extraction("paper1.md", [{"case_genotype_1": 45, ...}])

    # Stage 4 — Export
    pu.build_csv()
    pu.validate_and_report()
"""

import json
import csv
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

SKILL_DIR = Path(__file__).parent

with open(SKILL_DIR / "extraction_schema.json", "r", encoding="utf-8") as f:
    SCHEMA = json.load(f)

_initialized = False
_wd = Path()
MARKDOWN_DIR = Path()
RESULTS_DIR = Path()
SCREENING_DIR = Path()
EXTRACTIONS_DIR = Path()
SUMMARY_DIR = Path()


def init(workdir: str):
    """
    Initialize paper_utils with a user's working directory.

    The working directory should contain:
        papers/     — PDF files (input)
        markdown/   — converted markdown files (created by Stage 1)
        results/    — screening, extractions, CSV output (created)
    """
    global _initialized, _wd, MARKDOWN_DIR, RESULTS_DIR, SCREENING_DIR, EXTRACTIONS_DIR, SUMMARY_DIR
    _wd = Path(workdir).resolve()
    MARKDOWN_DIR = _wd / "markdown"
    RESULTS_DIR = _wd / "results"
    SCREENING_DIR = RESULTS_DIR / "screening"
    EXTRACTIONS_DIR = RESULTS_DIR / "extractions"
    SUMMARY_DIR = RESULTS_DIR / "summary"
    _initialized = True


def _check_init():
    if not _initialized:
        raise RuntimeError("paper_utils not initialized. Call pu.init(workdir) first.")


def _ensure_dirs():
    for d in [SCREENING_DIR, EXTRACTIONS_DIR, SUMMARY_DIR]:
        d.mkdir(parents=True, exist_ok=True)


def list_markdown_files() -> List[Path]:
    _check_init()
    return sorted(MARKDOWN_DIR.glob("*.md"))


def get_screening_criteria() -> str:
    return SCHEMA["screening"]["criteria"]


def get_extraction_schema() -> Dict:
    return {
        "prompt": SCHEMA["extraction"]["prompt"],
        "output_schema": SCHEMA["extraction"]["output_schema"],
    }


def get_validation_rules() -> List[Dict]:
    return SCHEMA["validation"]["rules"]


# ===================== Screening =====================

def get_pending_screening() -> List[Tuple[str, Optional[str]]]:
    _check_init()
    _ensure_dirs()
    md_files = list_markdown_files()
    existing = load_screening_results()

    result = []
    for f in md_files:
        filename = f.name
        if filename in existing:
            result.append((filename, existing[filename].get("verdict")))
        else:
            result.append((filename, None))
    return result


def load_screening_results() -> Dict[str, Dict]:
    _check_init()
    _ensure_dirs()
    screening_file = SCREENING_DIR / "screening_summary.json"
    if screening_file.exists():
        return json.loads(screening_file.read_text(encoding="utf-8"))
    return {}


def save_screening(filename: str, verdict: str, reason: str):
    _check_init()
    _ensure_dirs()
    results = load_screening_results()
    results[filename] = {
        "filename": filename,
        "verdict": verdict,
        "reason": reason,
    }
    screening_file = SCREENING_DIR / "screening_summary.json"
    screening_file.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def get_screening_stats() -> Dict[str, int]:
    _check_init()
    results = load_screening_results()
    total = len(list_markdown_files())
    screened = len(results)
    included = sum(1 for r in results.values() if r.get("verdict") == "INCLUDE")
    excluded = sum(1 for r in results.values() if r.get("verdict") == "EXCLUDE")
    return {
        "total": total,
        "screened": screened,
        "pending": total - screened,
        "included": included,
        "excluded": excluded,
    }


# ===================== Extraction =====================

def get_pending_extraction() -> List[Tuple[str, str]]:
    _check_init()
    _ensure_dirs()
    screening = load_screening_results()
    included = [
        (name, info.get("verdict", ""))
        for name, info in screening.items()
        if info.get("verdict") == "INCLUDE"
    ]

    result = []
    for filename, verdict in included:
        ext_file = EXTRACTIONS_DIR / (Path(filename).stem + ".json")
        if ext_file.exists():
            continue
        result.append((filename, verdict))
    return result


def get_all_extracted() -> Dict[str, int]:
    _check_init()
    _ensure_dirs()
    result = {}
    for ext_file in sorted(EXTRACTIONS_DIR.glob("*.json")):
        records = json.loads(ext_file.read_text(encoding="utf-8"))
        result[ext_file.name] = len(records)
    return result


def save_extraction(filename: str, data: List[Dict[str, Any]]):
    _check_init()
    _ensure_dirs()

    for record in data:
        record["_source_file"] = filename

    stem = Path(filename).stem
    ext_file = EXTRACTIONS_DIR / f"{stem}.json"
    ext_file.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    _rebuild_summary()


def _rebuild_summary():
    _ensure_dirs()
    all_records = []
    for ext_file in sorted(EXTRACTIONS_DIR.glob("*.json")):
        try:
            records = json.loads(ext_file.read_text(encoding="utf-8"))
            all_records.extend(records)
        except Exception:
            pass
    summary_file = SUMMARY_DIR / "all_extractions.json"
    summary_file.write_text(
        json.dumps(all_records, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_all_extractions() -> List[Dict[str, Any]]:
    _check_init()
    _ensure_dirs()
    _rebuild_summary()
    summary_file = SUMMARY_DIR / "all_extractions.json"
    if summary_file.exists():
        return json.loads(summary_file.read_text(encoding="utf-8"))
    return []


# ===================== Validation =====================

def validate_record(record: Dict[str, Any]) -> List[str]:
    issues = []
    for rule in get_validation_rules():
        if rule.get("type") == "sum_check":
            vals = [record.get(f) for f in rule["fields"]]
            total = record.get(rule["total_field"])
            tolerance = rule.get("tolerance", 0)
            if all(isinstance(v, (int, float)) for v in vals) and isinstance(total, (int, float)):
                expected = sum(v for v in vals if v is not None)
                if abs(expected - total) > tolerance:
                    issues.append(
                        f"{rule['total_field']}={total} but sum={'+'.join(rule['fields'])}={expected}"
                    )
    return issues


def validate_and_report() -> Dict[str, Any]:
    _check_init()
    _ensure_dirs()
    all_records = load_all_extractions()

    errors = [r for r in all_records if r.get("_error")]
    valid = [r for r in all_records if not r.get("_error")]

    total_issues = 0
    issue_details = []
    for record in valid:
        issues = validate_record(record)
        if issues:
            total_issues += len(issues)
            issue_details.append({
                "source": record.get("_source_file", "unknown"),
                "issues": issues,
            })

    report = {
        "total_records": len(all_records),
        "error_records": len(errors),
        "valid_records": len(valid),
        "validation_issues": total_issues,
        "issue_details": issue_details,
        "sources": list(set(r.get("_source_file", "unknown") for r in all_records)),
    }

    report_file = SUMMARY_DIR / "validation_report.json"
    report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


# ===================== CSV Export =====================

def build_csv() -> Path:
    _check_init()
    _ensure_dirs()
    all_records = load_all_extractions()

    fieldnames = [
        "source_file", "snp_id", "phenotype", "ethnicity",
        "diagnosis_criteria", "source", "genotype_model",
        "case_genotype_1", "case_genotype_2", "case_genotype_3", "case_total",
        "control_genotype_1", "control_genotype_2", "control_genotype_3", "control_total",
        "hwe_pvalue", "notes", "validation_errors",
    ]

    csv_path = SUMMARY_DIR / "extracted_data.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()

        for record in all_records:
            if record.get("_error"):
                continue

            row = {}
            for k in fieldnames:
                if k == "source_file":
                    row[k] = record.get("_source_file", "")
                elif k == "validation_errors":
                    issues = validate_record(record)
                    row[k] = "; ".join(issues) if issues else ""
                else:
                    row[k] = record.get(k, "")

            writer.writerow(row)

    return csv_path


# ===================== Pipeline Status =====================

def get_pipeline_status() -> Dict[str, Any]:
    _check_init()
    _ensure_dirs()
    return {
        "workdir": str(_wd),
        "markdown_files": len(list_markdown_files()),
        "screening": get_screening_stats(),
        "extracted": get_all_extracted(),
        "pending_extraction": get_pending_extraction(),
    }


def markdown_path(filename: str) -> Path:
    _check_init()
    return MARKDOWN_DIR / filename
