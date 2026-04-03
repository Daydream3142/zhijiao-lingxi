"""Text extraction utilities for various file formats.

Shared by resource upload background tasks and ResourceScanner.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def extract_text_from_file(file_path: str, ext: str) -> str:
    """Extract text content from a file.

    Args:
        file_path: Absolute path to the file.
        ext: File extension (lowercase, without dot).

    Returns:
        Extracted text, or empty string if extraction fails or format unsupported.
    """
    try:
        if ext == "pdf":
            return _extract_pdf(file_path)
        elif ext == "docx":
            return _extract_docx(file_path)
        elif ext == "pptx":
            return _extract_pptx(file_path)
        elif ext == "txt":
            return _extract_txt(file_path)
        else:
            return ""
    except Exception:
        logger.exception("Failed to extract text from %s", file_path)
        return ""


def _extract_pdf(file_path: str) -> str:
    """Extract text from PDF using pymupdf."""
    import fitz

    doc = fitz.open(file_path)
    pages = []
    for page in doc:
        pages.append(page.get_text())
    doc.close()
    return "\n\n".join(pages)


def _extract_docx(file_path: str) -> str:
    """Extract text from DOCX using python-docx."""
    from docx import Document

    doc = Document(file_path)
    return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())


def _extract_pptx(file_path: str) -> str:
    """Extract text from PPTX using python-pptx."""
    from pptx import Presentation

    prs = Presentation(file_path)
    texts = []
    for slide in prs.slides:
        slide_texts = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    text = para.text.strip()
                    if text:
                        slide_texts.append(text)
        if slide_texts:
            texts.append("\n".join(slide_texts))
    return "\n\n".join(texts)


def _extract_txt(file_path: str) -> str:
    """Read plain text file."""
    with open(file_path, encoding="utf-8", errors="ignore") as f:
        return f.read()
