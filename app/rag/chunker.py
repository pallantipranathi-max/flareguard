"""
Page-Aware Overlapping Document Chunker (app/rag/chunker.py).

Splits page-delimited NDMA SOP Markdown documents into overlapping chunks while preserving
document IDs, page numbers, and section headings for exact citation grounding.
"""

import re
from dataclasses import dataclass
from pathlib import Path

PAGE_MARKER_PATTERN = re.compile(r"\[PAGE\s+(\d+)\]", re.IGNORECASE)


@dataclass(frozen=True)
class SOPChunk:
    """Single retrievable SOP text chunk with verified source and page provenance."""

    chunk_id: str
    doc_id: str
    source_file: str
    page_number: int
    section_title: str
    text: str


def chunk_sop_markdown(
    markdown_text: str,
    source_file: str = "ndma_industrial_fire_sop.md",
    chunk_size: int = 550,
    chunk_overlap: int = 100,
) -> list[SOPChunk]:
    """Split a page-delimited SOP Markdown document into overlapping, page-cited chunks."""
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be strictly smaller than chunk_size")

    parts = PAGE_MARKER_PATTERN.split(markdown_text)
    chunks: list[SOPChunk] = []

    # parts structure: [preamble, page_num_1, page_body_1, page_num_2, page_body_2, ...]
    for idx in range(1, len(parts), 2):
        page_number = int(parts[idx])
        page_body = parts[idx + 1].strip()
        if not page_body:
            continue

        doc_id = f"NDMA-SOP-P{page_number}"
        current_section = f"Page {page_number} General Protocol"

        for line in page_body.splitlines():
            stripped = line.strip()
            if stripped.startswith("Document ID:"):
                doc_id = stripped.split("|")[0].replace("Document ID:", "").strip()
            elif stripped.startswith("## "):
                current_section = stripped.lstrip("#").strip()

        # Split page body into overlapping windows preserving word boundaries
        step = max(1, chunk_size - chunk_overlap)
        start = 0
        chunk_idx = 0

        while start < len(page_body):
            end = min(len(page_body), start + chunk_size)
            if end < len(page_body):
                last_space = page_body.rfind(" ", start + step // 2, end)
                if last_space != -1:
                    end = last_space

            segment = page_body[start:end].strip()
            if segment:
                # Extract closest section header inside segment if present
                for seg_line in segment.splitlines():
                    if seg_line.strip().startswith("## "):
                        current_section = seg_line.strip().lstrip("#").strip()

                chunk_id = f"{doc_id}-P{page_number}-C{chunk_idx}"
                chunks.append(
                    SOPChunk(
                        chunk_id=chunk_id,
                        doc_id=doc_id,
                        source_file=source_file,
                        page_number=page_number,
                        section_title=current_section,
                        text=segment,
                    )
                )
                chunk_idx += 1

            if end >= len(page_body):
                break
            next_start = page_body.find(" ", max(start + 1, end - chunk_overlap))
            start = next_start + 1 if next_start != -1 and next_start < end else end

    return chunks


def load_and_chunk_sop_directory(
    sop_dir: Path | str = Path("data/sops"),
    chunk_size: int = 550,
    chunk_overlap: int = 100,
) -> list[SOPChunk]:
    """Load all .md SOP documents from `sop_dir` and return all page-cited chunks."""
    directory = Path(sop_dir)
    if not directory.exists():
        return []

    all_chunks: list[SOPChunk] = []
    for md_path in sorted(directory.glob("*.md")):
        content = md_path.read_text(encoding="utf-8")
        all_chunks.extend(
            chunk_sop_markdown(
                markdown_text=content,
                source_file=md_path.name,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
        )
    return all_chunks
