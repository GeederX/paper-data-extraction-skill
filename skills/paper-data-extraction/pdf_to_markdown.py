"""
Stage 1: PDF to Markdown Converter (Table-Aware)

Uses pymupdf4llm to convert PDFs to markdown while preserving table structure,
so data tables stay readable (and quotable as evidence) for the extraction stage.

Usage:
    python pdf_to_markdown.py /path/to/project
"""

import sys
import json
from pathlib import Path
from tqdm import tqdm
import pymupdf4llm

SKILL_DIR = Path(__file__).parent


def convert_pdf_to_markdown(pdf_path: Path, md_path: Path) -> bool:
    try:
        md_text = pymupdf4llm.to_markdown(str(pdf_path))
        md_path.write_text(md_text, encoding="utf-8")
        return True
    except Exception as e:
        print(f"  [ERROR] {pdf_path.name}: {e}")
        return False


def batch_convert(workdir: Path):
    papers_dir = workdir / "papers"
    markdown_dir = workdir / "markdown"
    markdown_dir.mkdir(parents=True, exist_ok=True)

    pdf_files = sorted(
        [f for f in papers_dir.iterdir() if f.suffix.lower() == ".pdf" and f.is_file()]
    )
    total = len(pdf_files)

    if total == 0:
        print(f"[ERROR] No PDF files found in {papers_dir}")
        return

    print(f"Found {total} PDF files in {papers_dir}")
    print(f"Output: {markdown_dir}\n")

    files_to_convert = []
    skipped = 0

    for pdf_file in pdf_files:
        md_path = markdown_dir / (pdf_file.stem + ".md")
        if md_path.exists():
            skipped += 1
        else:
            files_to_convert.append((pdf_file, md_path))

    print(f"Already converted: {skipped}")
    print(f"To convert: {len(files_to_convert)}\n")

    if not files_to_convert:
        print("All files already converted.")
        return

    success = 0
    failed = 0

    for pdf_file, md_path in tqdm(files_to_convert, desc="Converting PDFs", unit="file"):
        if convert_pdf_to_markdown(pdf_file, md_path):
            success += 1
        else:
            failed += 1

    print(f"\nDone. Success: {success}, Failed: {failed}, Skipped: {skipped}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python pdf_to_markdown.py <workdir>")
        print("  workdir — project directory containing papers/")
        sys.exit(1)

    workdir = Path(sys.argv[1]).resolve()
    if not (workdir / "papers").is_dir():
        print(f"[ERROR] papers/ directory not found in {workdir}")
        sys.exit(1)

    print("=" * 60)
    print("Stage 1: PDF → Markdown (Table-Aware)")
    print("=" * 60)
    batch_convert(workdir)
