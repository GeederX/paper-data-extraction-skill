"""
Paper Utilities — Agent Interface

Domain-agnostic state management, CSV export, and validation for the paper data
extraction pipeline. Everything task-specific (what to screen for, which record
types and fields to extract, which validation rules to apply) lives in the
project's `schema.json` — this module only enforces and exports it.

The agent IS the LLM: it reads markdown files directly and uses these utilities
to track progress, save results, and build one CSV per record type.

Setup (call once before any other function):
    import paper_utils as pu
    pu.init("/path/to/user/project")                       # reads <project>/schema.json
    pu.init("/path/to/user/project", schema_path="...")    # or an explicit schema

Usage:
    # Stage 2 — Screening (skipped when the schema sets screening.enabled = false)
    pu.get_pending_screening()             # [("paper1.md", None), ...]
    pu.save_screening("paper1.md", "INCLUDE", "Table 2 reports per-group counts")
    pu.get_screening_stats()               # {"enabled": True, "total": 3, ...}

    # Stage 3 — Extraction
    pu.get_extraction_spec()               # record types, fields, rules — as prompt text
    pu.save_extraction("paper1.md", {      # {record_type: [records]} or [records]
        "measurement": [{"value": 12.5, "_evidence": {"quote": "12.5 mg", "location": "Table 1"}}],
    })
    pu.save_extraction("paper1.md", [{"_record_type": "setup", "hardware": "8xA100"}], merge=True)

    # Stage 4 — Export
    pu.build_csv()                         # {record_type: Path, "combined": Path}
    pu.validate_and_report()
"""

import csv
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SKILL_DIR = Path(__file__).parent
TEMPLATE_PATH = SKILL_DIR / "schema.template.json"
EXAMPLES_DIR = SKILL_DIR / "examples"

VERDICTS = ("INCLUDE", "EXCLUDE", "DUPLICATE")
FIELD_TYPES = ("string", "integer", "number", "boolean")
RULE_TYPES = ("enum", "range", "regex", "sum_check")
EVIDENCE_COLUMNS = ("evidence_quote", "evidence_location", "evidence_page")
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

SCHEMA: Optional[Dict[str, Any]] = None
SCHEMA_PATH: Optional[Path] = None

_initialized = False
_wd = Path()
MARKDOWN_DIR = Path()
RESULTS_DIR = Path()
SCREENING_DIR = Path()
EXTRACTIONS_DIR = Path()
SUMMARY_DIR = Path()
CSV_DIR = Path()


# ===================== Schema =====================

def init(workdir: str, schema_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Initialize paper_utils with a user's working directory and its task schema.

    The working directory should contain:
        schema.json — task definition (screening criteria, record types, validation rules)
        papers/     — PDF files (input)
        markdown/   — converted markdown files (created by Stage 1)
        results/    — screening, extractions, CSV output (created on demand)
    """
    global _initialized, _wd, MARKDOWN_DIR, RESULTS_DIR, SCREENING_DIR
    global EXTRACTIONS_DIR, SUMMARY_DIR, CSV_DIR, SCHEMA_PATH
    _wd = Path(workdir).expanduser().resolve()
    MARKDOWN_DIR = _wd / "markdown"
    RESULTS_DIR = _wd / "results"
    SCREENING_DIR = RESULTS_DIR / "screening"
    EXTRACTIONS_DIR = RESULTS_DIR / "extractions"
    SUMMARY_DIR = RESULTS_DIR / "summary"
    CSV_DIR = SUMMARY_DIR / "csv"
    SCHEMA_PATH = Path(schema_path).expanduser().resolve() if schema_path else _wd / "schema.json"
    _initialized = True
    return load_schema()


def load_schema(schema_path: Optional[str] = None) -> Dict[str, Any]:
    """(Re)read the task schema. Pass a path to switch schemas, or call with no
    argument to pick up edits to the active one."""
    global SCHEMA, SCHEMA_PATH
    if schema_path is not None:
        SCHEMA_PATH = Path(schema_path).expanduser().resolve()
    if SCHEMA_PATH is None:
        raise RuntimeError("paper_utils not initialized. Call pu.init(workdir) first.")
    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(
            f"Schema not found: {SCHEMA_PATH}\n"
            f"Write a task schema there before screening/extraction "
            f"(blank template: {TEMPLATE_PATH}; worked examples: {EXAMPLES_DIR})."
        )
    try:
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"Schema is not valid JSON: {SCHEMA_PATH}: {e}") from e

    problems = check_schema(schema)
    if problems:
        raise ValueError(
            f"Invalid schema {SCHEMA_PATH}:\n  - " + "\n  - ".join(problems)
        )
    SCHEMA = schema
    return SCHEMA


def schema_template() -> Dict[str, Any]:
    """The blank schema template shipped with the skill (fill it in, then
    pu.write_schema(path, filled))."""
    return json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))


def write_schema(path: str, schema: Dict[str, Any]) -> Path:
    """Validate a schema object and write it to `path`. Reloads automatically when
    `path` is the active schema."""
    problems = check_schema(schema)
    if problems:
        raise ValueError("Invalid schema:\n  - " + "\n  - ".join(problems))
    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
    if target == SCHEMA_PATH:
        load_schema()
    return target


def check_schema(schema: Any) -> List[str]:
    """Return a list of structural problems with a schema (empty list = valid)."""
    problems: List[str] = []
    if not isinstance(schema, dict):
        return ["schema must be a JSON object"]

    if not _as_text(schema.get("task_description")).strip():
        problems.append("task_description must be a non-empty string")

    screening = schema.get("screening")
    if not isinstance(screening, dict):
        problems.append("screening must be an object with 'enabled' and 'criteria'")
    else:
        if not isinstance(screening.get("enabled"), bool):
            problems.append("screening.enabled must be true or false")
        elif screening["enabled"] and not _as_text(screening.get("criteria")).strip():
            problems.append(
                "screening.criteria must be non-empty when screening.enabled is true"
            )

    types: Dict[str, Any] = {}
    extraction = schema.get("extraction")
    if not isinstance(extraction, dict):
        problems.append("extraction must be an object")
    else:
        if not isinstance(extraction.get("provenance"), bool):
            problems.append("extraction.provenance must be true or false")
        declared = extraction.get("record_types")
        if not isinstance(declared, dict) or not declared:
            problems.append("extraction.record_types must be a non-empty object")
        else:
            types = declared
            for tname, tspec in types.items():
                if not _NAME_RE.match(str(tname)):
                    problems.append(
                        f"record type '{tname}' must match {_NAME_RE.pattern}"
                    )
                    continue
                fields = tspec.get("fields") if isinstance(tspec, dict) else None
                if not isinstance(fields, dict) or not fields:
                    problems.append(f"record type '{tname}' needs a non-empty 'fields' object")
                    continue
                for fname, fspec in fields.items():
                    if not _NAME_RE.match(str(fname)):
                        problems.append(
                            f"{tname}.{fname}: field names must match {_NAME_RE.pattern}"
                        )
                        continue
                    if isinstance(fspec, str):
                        continue
                    if not isinstance(fspec, dict):
                        problems.append(
                            f"{tname}.{fname}: field spec must be a string (description) "
                            f"or an object"
                        )
                        continue
                    ftype = fspec.get("type", "string")
                    if ftype not in FIELD_TYPES:
                        problems.append(
                            f"{tname}.{fname}: type '{ftype}' must be one of {list(FIELD_TYPES)}"
                        )
                    if "required" in fspec and not isinstance(fspec["required"], bool):
                        problems.append(f"{tname}.{fname}: required must be true or false")

    field_index = {
        tname: set(tspec.get("fields", {}))
        for tname, tspec in types.items()
        if isinstance(tspec, dict) and isinstance(tspec.get("fields"), dict)
    }

    validation = schema.get("validation", {})
    if not isinstance(validation, dict):
        problems.append("validation must be an object with a 'rules' list")
        rules: List[Any] = []
    else:
        rules = validation.get("rules", [])
        if not isinstance(rules, list):
            problems.append("validation.rules must be a list")
            rules = []
    for i, rule in enumerate(rules):
        if not isinstance(rule, dict):
            problems.append(f"validation.rules[{i}] must be an object")
            continue
        rtype = rule.get("type")
        where = f"validation.rules[{i}] ({rtype})"
        if rtype not in RULE_TYPES:
            problems.append(f"{where}: type must be one of {list(RULE_TYPES)}")
            continue

        scope = rule.get("record_type")
        if scope is not None and scope not in types:
            problems.append(f"{where}: record_type '{scope}' is not declared in record_types")
            continue

        names: List[str] = []
        if rtype == "sum_check":
            parts = rule.get("fields")
            if not isinstance(parts, list) or len(parts) < 2:
                problems.append(f"{where}: needs 'fields' listing at least 2 field names")
                parts = []
            total = rule.get("total_field")
            if not isinstance(total, str) or not total:
                problems.append(f"{where}: needs 'total_field'")
            else:
                parts = list(parts) + [total]
            tol = rule.get("tolerance", 0)
            if not isinstance(tol, (int, float)) or isinstance(tol, bool):
                problems.append(f"{where}: tolerance must be a number")
            names = [str(p) for p in parts]
        else:
            field = rule.get("field")
            if not isinstance(field, str) or not field:
                problems.append(f"{where}: needs 'field'")
            else:
                names = [field]

        if rtype == "enum":
            allowed = rule.get("allowed")
            if not isinstance(allowed, list) or not allowed:
                problems.append(f"{where}: needs a non-empty 'allowed' list")
        elif rtype == "range":
            if rule.get("min") is None and rule.get("max") is None:
                problems.append(f"{where}: needs 'min' and/or 'max'")
        elif rtype == "regex":
            pattern = rule.get("pattern")
            if not isinstance(pattern, str) or not pattern:
                problems.append(f"{where}: needs a 'pattern'")
            else:
                try:
                    re.compile(pattern)
                except re.error as e:
                    problems.append(f"{where}: invalid regex: {e}")

        for fname in names:
            if scope is not None:
                if fname not in field_index.get(scope, set()):
                    problems.append(
                        f"{where}: field '{fname}' is not declared in record type '{scope}'"
                    )
            elif not any(fname in fields for fields in field_index.values()):
                problems.append(f"{where}: field '{fname}' is not declared in any record type")

    return problems


def _check_init():
    if not _initialized or SCHEMA is None:
        raise RuntimeError("paper_utils not initialized. Call pu.init(workdir) first.")


def _ensure_dirs():
    for d in [SCREENING_DIR, EXTRACTIONS_DIR, SUMMARY_DIR, CSV_DIR]:
        d.mkdir(parents=True, exist_ok=True)


def _as_text(value: Any) -> str:
    """Prose schema values accept a string or a list of lines."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(str(v) for v in value)
    return str(value)


def get_task() -> Dict[str, str]:
    _check_init()
    return {
        "name": str(SCHEMA.get("task_name") or ""),
        "description": _as_text(SCHEMA.get("task_description")),
    }


def get_record_types() -> Dict[str, Dict[str, Any]]:
    _check_init()
    return SCHEMA["extraction"]["record_types"]


def get_record_fields(record_type: str) -> List[Dict[str, Any]]:
    """Normalized field specs for a record type, in declaration order."""
    _check_init()
    types = get_record_types()
    if record_type not in types:
        raise ValueError(f"Unknown record type '{record_type}'; schema declares {sorted(types)}")
    fields = types[record_type].get("fields", {})
    normalized = []
    for name, spec in fields.items():
        spec = {"description": spec} if isinstance(spec, str) else dict(spec)
        normalized.append({
            "name": name,
            "type": spec.get("type", "string"),
            "required": bool(spec.get("required", False)),
            "unit": spec.get("unit"),
            "description": _as_text(spec.get("description")),
        })
    return normalized


def get_extraction_spec() -> str:
    """The extraction contract for this task, rendered as prompt text for the agent."""
    _check_init()
    task = get_task()
    provenance = _provenance_enabled()
    lines = [f"Task: {task['name']} — {task['description']}" if task["name"] else f"Task: {task['description']}"]

    instructions = _as_text(SCHEMA["extraction"].get("instructions")).strip()
    if instructions:
        lines += ["", "Extraction instructions:", instructions]

    lines += ["", f"Provenance: {'required' if provenance else 'off'}"]
    if provenance:
        lines.append(
            'Every record must carry "_evidence": {"quote": <verbatim source text>, '
            '"location": <table/section>, "page": <number>}.'
        )

    lines += ["", "Record types:"]
    for tname, tspec in get_record_types().items():
        description = _as_text(tspec.get("description")).strip()
        lines.append(f"\n[{tname}] {description}".rstrip())
        for field in get_record_fields(tname):
            bits = [field["type"]]
            if field["required"]:
                bits.append("required")
            if field["unit"]:
                bits.append(f"unit={field['unit']}")
            lines.append(f"  - {field['name']} ({', '.join(bits)}): {field['description']}")

    rules = get_validation_rules()
    if rules:
        lines += ["", "Validation rules (violations are reported, fix the record instead):"]
        lines += [f"  - {json.dumps(rule, ensure_ascii=False)}" for rule in rules]

    lines += [
        "",
        "Output rules:",
        "- Use null for values the paper does not report — never 0 and never \"N/A\".",
        "- One record per reported unit of data, as described by each record type above.",
        "- A paper with no extractable data gets a single error record: {\"_error\": \"reason\"}.",
    ]
    return "\n".join(lines)


def get_validation_rules() -> List[Dict[str, Any]]:
    _check_init()
    return list((SCHEMA.get("validation") or {}).get("rules", []))


def _provenance_enabled() -> bool:
    return bool(SCHEMA["extraction"].get("provenance", False))


def list_markdown_files() -> List[Path]:
    _check_init()
    return sorted(MARKDOWN_DIR.glob("*.md"))


def markdown_path(filename: str) -> Path:
    _check_init()
    return MARKDOWN_DIR / filename


def extraction_path(filename: str) -> Path:
    _check_init()
    return EXTRACTIONS_DIR / (Path(filename).stem + ".json")


# ===================== Screening =====================

def screening_enabled() -> bool:
    _check_init()
    return bool(SCHEMA["screening"]["enabled"])


def get_screening_criteria() -> str:
    _check_init()
    return _as_text(SCHEMA["screening"].get("criteria")).strip()


def get_pending_screening() -> List[Tuple[str, Optional[str]]]:
    """(filename, verdict-or-None) for every markdown file. Empty when screening
    is disabled in the schema."""
    _check_init()
    _ensure_dirs()
    if not screening_enabled():
        return []
    existing = load_screening_results()
    return [
        (f.name, existing[f.name].get("verdict") if f.name in existing else None)
        for f in list_markdown_files()
    ]


def load_screening_results() -> Dict[str, Dict]:
    _check_init()
    _ensure_dirs()
    screening_file = SCREENING_DIR / "screening_summary.json"
    if screening_file.exists():
        return json.loads(screening_file.read_text(encoding="utf-8"))
    return {}


def save_screening(filename: str, verdict: str, reason: str):
    """Record a screening verdict. Verdict must be INCLUDE, EXCLUDE or DUPLICATE."""
    _check_init()
    _ensure_dirs()
    if not screening_enabled():
        raise RuntimeError(
            "screening.enabled is false in the schema — extract from every markdown file "
            "instead of screening."
        )
    verdict = str(verdict).strip().upper()
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {list(VERDICTS)}, got '{verdict}'")
    if not str(reason).strip():
        raise ValueError("reason must not be empty — state what in the paper drove the verdict")

    results = load_screening_results()
    results[filename] = {"filename": filename, "verdict": verdict, "reason": str(reason)}
    (SCREENING_DIR / "screening_summary.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def get_screening_stats() -> Dict[str, Any]:
    _check_init()
    results = load_screening_results()
    total = len(list_markdown_files())
    by_verdict: Dict[str, int] = {}
    for info in results.values():
        key = str(info.get("verdict", ""))
        by_verdict[key] = by_verdict.get(key, 0) + 1
    return {
        "enabled": screening_enabled(),
        "total": total,
        "screened": len(results),
        "pending": max(total - len(results), 0),
        "by_verdict": by_verdict,
    }


# ===================== Extraction =====================

def get_pending_extraction() -> List[Tuple[str, Optional[str]]]:
    """(filename, verdict-or-None) for papers that still need extraction. With
    screening disabled, every markdown file is a candidate."""
    _check_init()
    _ensure_dirs()
    if screening_enabled():
        candidates = sorted(
            (name, info.get("verdict"))
            for name, info in load_screening_results().items()
            if info.get("verdict") == "INCLUDE"
        )
    else:
        candidates = [(f.name, None) for f in list_markdown_files()]
    return [
        (name, verdict)
        for name, verdict in candidates
        if markdown_path(name).exists() and not extraction_path(name).exists()
    ]


def save_extraction(filename: str, data: Any, merge: bool = False):
    """
    Save extracted records for one paper.

    data — either {record_type: [record, ...]} or a flat [record, ...] where each
    record carries "_record_type" (it may be omitted when the schema declares a
    single record type). Records with an "_error" key are stored as-is.

    merge — keep record types already on disk that this call does not mention
    (default replaces the whole file).
    """
    _check_init()
    _ensure_dirs()
    records = _normalize_records(filename, data)

    ext_file = extraction_path(filename)
    if merge and ext_file.exists():
        incoming = {r.get("_record_type") for r in records}
        previous = json.loads(ext_file.read_text(encoding="utf-8"))
        records = [r for r in previous if r.get("_record_type") not in incoming] + records

    ext_file.write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _rebuild_summary()


def _normalize_records(filename: str, data: Any) -> List[Dict[str, Any]]:
    types = get_record_types()
    source = Path(filename).name

    if isinstance(data, dict):
        items: List[Dict[str, Any]] = []
        for tname, batch in data.items():
            if tname not in types:
                raise ValueError(
                    f"Unknown record type '{tname}'; schema declares {sorted(types)}"
                )
            if not isinstance(batch, list):
                raise ValueError(f"Record type '{tname}' must map to a list of records")
            for record in batch:
                if not isinstance(record, dict):
                    raise ValueError(f"Record type '{tname}' holds a non-object record: {record!r}")
                items.append({**record, "_record_type": tname})
    elif isinstance(data, list):
        items = []
        for record in data:
            if not isinstance(record, dict):
                raise ValueError(f"Records must be objects, got {record!r}")
            record = dict(record)
            tname = record.get("_record_type")
            if tname is None and not record.get("_error"):
                if len(types) == 1:
                    tname = next(iter(types))
                else:
                    raise ValueError(
                        f"Record is missing '_record_type' (schema declares {sorted(types)}): "
                        f"{record!r}"
                    )
            if tname is not None and tname not in types:
                raise ValueError(
                    f"Unknown record type '{tname}'; schema declares {sorted(types)}"
                )
            if tname is not None:
                record["_record_type"] = tname
            items.append(record)
    else:
        raise ValueError(
            "data must be a list of records or {record_type: [records]}, "
            f"got {type(data).__name__}"
        )

    for record in items:
        record["_source_file"] = source
    return items


def load_extraction(filename: str) -> List[Dict[str, Any]]:
    """The records saved for one paper (empty list when nothing is saved yet)."""
    _check_init()
    _ensure_dirs()
    ext_file = extraction_path(filename)
    if not ext_file.exists():
        return []
    return json.loads(ext_file.read_text(encoding="utf-8"))


def get_all_extracted() -> Dict[str, Dict[str, int]]:
    """{extraction file: {record type: record count}} (error records counted as "_error")."""
    _check_init()
    _ensure_dirs()
    result: Dict[str, Dict[str, int]] = {}
    for ext_file in sorted(EXTRACTIONS_DIR.glob("*.json")):
        counts: Dict[str, int] = {}
        for record in json.loads(ext_file.read_text(encoding="utf-8")):
            key = str(record.get("_record_type") or "_error")
            counts[key] = counts.get(key, 0) + 1
        result[ext_file.name] = counts
    return result


def _rebuild_summary():
    _ensure_dirs()
    records = load_all_extractions()
    (SUMMARY_DIR / "all_extractions.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def load_all_extractions() -> List[Dict[str, Any]]:
    _check_init()
    _ensure_dirs()
    records: List[Dict[str, Any]] = []
    for ext_file in sorted(EXTRACTIONS_DIR.glob("*.json")):
        try:
            data = json.loads(ext_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ValueError(f"Corrupt extraction file {ext_file}: {e}") from e
        if isinstance(data, list):
            records.extend(data)
    return records


# ===================== Validation =====================

def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _type_ok(value: Any, ftype: str) -> bool:
    if ftype == "boolean":
        return isinstance(value, bool)
    if ftype == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if ftype == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if ftype == "string":
        return isinstance(value, str)
    return True


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _apply_rule(rule: Dict[str, Any], record: Dict[str, Any]) -> List[str]:
    rtype = rule["type"]
    issues: List[str] = []

    if rtype == "sum_check":
        parts = [record.get(f) for f in rule["fields"]]
        total = record.get(rule["total_field"])
        if all(_is_number(p) for p in parts) and _is_number(total):
            expected = sum(parts)
            tolerance = rule.get("tolerance", 0)
            if abs(expected - total) > tolerance:
                joined = " + ".join(rule["fields"])
                issues.append(
                    f"{rule['total_field']}={total} but {joined}={expected} "
                    f"(tolerance {tolerance})"
                )
        return issues

    field = rule["field"]
    value = record.get(field)
    if _is_missing(value):
        return issues

    if rtype == "enum":
        if value not in rule["allowed"]:
            issues.append(f"{field}: {value!r} is not one of {rule['allowed']}")
    elif rtype == "range":
        if _is_number(value):
            low, high = rule.get("min"), rule.get("max")
            if low is not None and value < low:
                issues.append(f"{field}: {value} is below min {low}")
            if high is not None and value > high:
                issues.append(f"{field}: {value} is above max {high}")
    elif rtype == "regex":
        if isinstance(value, str) and not re.search(rule["pattern"], value):
            issues.append(f"{field}: {value!r} does not match /{rule['pattern']}/")
    return issues


def validate_record(record: Dict[str, Any]) -> List[str]:
    """Schema conformance issues for one record (empty list = clean)."""
    _check_init()
    if not isinstance(record, dict) or record.get("_error"):
        return []

    tname = record.get("_record_type")
    types = get_record_types()
    if tname not in types:
        return [f"_record_type: {tname!r} is not declared in the schema ({sorted(types)})"]

    issues: List[str] = []
    declared = {f["name"]: f for f in get_record_fields(tname)}
    for name, field in declared.items():
        value = record.get(name)
        if _is_missing(value):
            if field["required"]:
                issues.append(f"{name}: required but missing")
            continue
        if not _type_ok(value, field["type"]):
            issues.append(
                f"{name}: expected {field['type']}, got {type(value).__name__} ({value!r})"
            )

    for key in record:
        if not key.startswith("_") and key not in declared:
            issues.append(f"{key}: not declared in record type '{tname}'")

    if _provenance_enabled():
        evidence = record.get("_evidence")
        if not isinstance(evidence, dict) or _is_missing(evidence.get("quote")):
            issues.append("_evidence.quote: missing (provenance is enabled — quote the source text)")

    for rule in get_validation_rules():
        if rule.get("record_type") and rule["record_type"] != tname:
            continue
        issues.extend(_apply_rule(rule, record))
    return issues


def validate_and_report() -> Dict[str, Any]:
    """Validate every saved record, write results/summary/validation_report.json."""
    _check_init()
    _ensure_dirs()
    records = load_all_extractions()

    errors = [r for r in records if r.get("_error")]
    valid = [r for r in records if not r.get("_error")]

    by_type: Dict[str, int] = {}
    for record in records:
        key = str(record.get("_record_type") or "_error")
        by_type[key] = by_type.get(key, 0) + 1

    issue_details = []
    for index, record in enumerate(valid):
        issues = validate_record(record)
        if issues:
            issue_details.append({
                "source": record.get("_source_file", "unknown"),
                "record_type": record.get("_record_type"),
                "record_index": index,
                "issues": issues,
            })

    report = {
        "task_name": get_task()["name"],
        "total_records": len(records),
        "valid_records": len(valid),
        "error_records": len(errors),
        "records_by_type": by_type,
        "validation_issues": sum(len(d["issues"]) for d in issue_details),
        "issue_details": issue_details,
        "sources": sorted({str(r.get("_source_file", "unknown")) for r in records}),
    }
    (SUMMARY_DIR / "validation_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


# ===================== CSV Export =====================

def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return "; ".join(_csv_value(v) for v in value)
    return str(value)


def _write_csv(path: Path, records: List[Dict[str, Any]], columns: List[str],
               provenance: bool, with_type: bool) -> None:
    header = ["source_file"]
    if with_type:
        header.append("record_type")
    header += columns
    if provenance:
        header += list(EVIDENCE_COLUMNS)
    header.append("validation_errors")

    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        for record in records:
            row: Dict[str, Any] = {"source_file": record.get("_source_file", "")}
            if with_type:
                row["record_type"] = record.get("_record_type", "")
            row.update({c: _csv_value(record.get(c)) for c in columns})
            if provenance:
                evidence = record.get("_evidence") if isinstance(record.get("_evidence"), dict) else {}
                row["evidence_quote"] = _csv_value(evidence.get("quote"))
                row["evidence_location"] = _csv_value(evidence.get("location"))
                row["evidence_page"] = _csv_value(evidence.get("page"))
            row["validation_errors"] = "; ".join(validate_record(record))
            writer.writerow(row)


def _columns(declared: List[str], records: List[Dict[str, Any]]) -> List[str]:
    """Declared fields first (schema order), then undeclared keys in first-seen order."""
    columns = list(declared)
    for record in records:
        for key in record:
            if not key.startswith("_") and key not in columns:
                columns.append(key)
    return columns


def build_csv() -> Dict[str, Path]:
    """
    Write one CSV per record type (results/summary/csv/<type>.csv) plus a combined
    results/summary/extracted_data.csv. Returns {record_type: path, "combined": path}.
    """
    _check_init()
    _ensure_dirs()
    records = [r for r in load_all_extractions() if not r.get("_error")]
    provenance = _provenance_enabled() or any(
        isinstance(r.get("_evidence"), dict) for r in records
    )

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for record in records:
        grouped.setdefault(str(record.get("_record_type")), []).append(record)

    paths: Dict[str, Path] = {}
    for tname in get_record_types():
        declared = [f["name"] for f in get_record_fields(tname)]
        rows = grouped.get(tname, [])
        path = CSV_DIR / f"{tname}.csv"
        _write_csv(path, rows, _columns(declared, rows), provenance, with_type=False)
        paths[tname] = path

    combined_columns: List[str] = []
    for tname in get_record_types():
        for field in get_record_fields(tname):
            if field["name"] not in combined_columns:
                combined_columns.append(field["name"])
    combined_columns = _columns(combined_columns, records)
    combined_path = SUMMARY_DIR / "extracted_data.csv"
    _write_csv(combined_path, records, combined_columns, provenance, with_type=True)
    paths["combined"] = combined_path

    _rebuild_summary()
    return paths


# ===================== Pipeline Status =====================

def get_pipeline_status() -> Dict[str, Any]:
    _check_init()
    _ensure_dirs()
    return {
        "workdir": str(_wd),
        "schema_path": str(SCHEMA_PATH),
        "task": get_task(),
        "record_types": sorted(get_record_types()),
        "markdown_files": len(list_markdown_files()),
        "screening": get_screening_stats(),
        "extracted": get_all_extracted(),
        "pending_extraction": [name for name, _ in get_pending_extraction()],
    }
