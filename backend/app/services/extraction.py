"""Text and structure extraction for uploaded omics documents.

The entry point is :func:`extract_text`, which routes a stored file to the
right extractor based on its extension and returns an :class:`ExtractionResult`.
Structured omics files (VCF/BED/tabular matrices) are also sniffed by
``app.services.omics_parser`` so the caller can persist machine-readable
content into ``Document.raw_extracted_json``.
"""

import gzip
import tempfile
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from email import message_from_bytes
from email.policy import default
from pathlib import Path

import pytesseract
from docx import Document
from PIL import Image
from pypdf import PdfReader

from app.integration.adapters import OMICS_ADAPTER as omics_adapter
from app.services.omics_parser import read_text


class UnsupportedFormat(Exception):
    """The file's inner format cannot be parsed yet (e.g. .xlsx)."""


# Cap on gzip-decompressed size. Uploads are capped at 10 MiB
# (settings.UPLOAD_MAX_SIZE), but a small .gz can expand orders of
# magnitude beyond that (a decompression bomb), so decompression streams
# to disk and aborts past 100 MiB -- 10x the upload cap, far above the
# expansion of any legitimate omics text file that fits the upload limit.
MAX_DECOMPRESSED_SIZE = 100 * 1024 * 1024
_DECOMPRESS_CHUNK_SIZE = 1024 * 1024


@dataclass
class ExtractionResult:
    kind: str  # pdf | image | docx | email | vcf | bed | matrix | text
    text: str = ""
    structure: dict | None = None


def extract_pdf(file: str) -> str:
    reader = PdfReader(file)
    pages = reader.pages
    texts = "\n".join(page.extract_text() for page in pages)

    return texts


def extract_img(file: str) -> str:
    image = Image.open(file)
    text = pytesseract.image_to_string(image)

    return text


def extract_docx(file: str) -> str:
    docs = Document(file)
    text = "\n".join(doc.text for doc in docs.paragraphs)
    table = ""
    for tables in docs.tables:
        for row in tables.rows:
            table += f"{[cell.text for cell in row.cells]}\n"

    return text + f"\n{table}"


def extract_email(file: str) -> str:
    with open(file, "rb") as f:
        message = message_from_bytes(f.read(), policy=default)

    body = message.get_body(preferencelist=("plain"))
    text = body.get_content() if body else ""

    return text


DOCUMENT_EXTRACTORS: dict[str, Callable[[str], str]] = {
    "pdf": extract_pdf,
    "image": extract_img,
    "docx": extract_docx,
    "email": extract_email,
}

TEXT_EXTENSIONS = {".txt", ".tsv", ".csv", ".vcf", ".bed"}

# Story 20 — the single source of truth the registry is checked against:
# every parser id that ``extract_text`` can actually dispatch, and every
# extension it routes. ``app.validation``/registry tests derive ``supported``
# claims from these constants so the registry can list only what exists.
SUPPORTED_PARSER_IDS: tuple[str, ...] = (
    "pdf",
    "image",
    "docx",
    "email",
    "text",
    "vcf",
    "bed",
    "matrix",
)
SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".docx",
        ".eml",
        ".zip",
        ".txt",
        ".tsv",
        ".csv",
        ".vcf",
        ".bed",
    }
)

# Extension → parser id used for the *statically* routed families; the text
# family (.txt/.tsv/.csv/.vcf/.bed) is resolved dynamically by the omics
# sniffers, so it is part of SUPPORTED_EXTENSIONS but not of this map.
STATIC_EXTRACTOR_BY_EXTENSION: dict[str, str] = {
    ".pdf": "pdf",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".docx": "docx",
    ".eml": "email",
}


def _sniff_zip(file: str) -> str:
    with zipfile.ZipFile(file) as archive:
        names = archive.namelist()
        if any(name.startswith("word/") for name in names):
            return "docx"
        if any(name.startswith("xl/") for name in names):
            return "xlsx"
    return "unknown"


def extract_text(
    file: str, *, max_decompressed_size: int = MAX_DECOMPRESSED_SIZE
) -> ExtractionResult:
    """Route a stored file to the right extractor and return its content."""
    path = Path(file)
    ext = path.suffix.lower()

    if ext == ".gz":
        # gzip-wrapped text (e.g. GEO supplementary `.fpkm_tracking.gz`):
        # decompress to a temp file and route on the inner extension; when
        # the inner suffix is unknown, route as tabular text so the matrix
        # sniffer can still classify it. Streamed with a size cap so a
        # decompression bomb cannot exhaust memory or disk.
        inner = path.stem  # e.g. GSE100001_genes-2.fpkm_tracking
        if Path(inner).suffix.lower() not in TEXT_EXTENSIONS:
            inner = f"{inner}.txt"
        temp = Path(tempfile.gettempdir()) / f"extract-{uuid.uuid4().hex}-{inner}"
        try:
            decompressed = 0
            with (
                gzip.open(path, "rb") as compressed,
                temp.open("wb") as out,
            ):
                while chunk := compressed.read(_DECOMPRESS_CHUNK_SIZE):
                    decompressed += len(chunk)
                    if decompressed > max_decompressed_size:
                        raise UnsupportedFormat(
                            "Decompressed file exceeds the "
                            f"{max_decompressed_size}-byte limit."
                        )
                    out.write(chunk)
            return extract_text(
                str(temp), max_decompressed_size=max_decompressed_size
            )
        finally:
            temp.unlink(missing_ok=True)

    static_parser = STATIC_EXTRACTOR_BY_EXTENSION.get(ext)
    if static_parser == "pdf":
        return ExtractionResult("pdf", extract_pdf(file))
    if static_parser == "image":
        return ExtractionResult("image", extract_img(file))
    if static_parser == "docx":
        return ExtractionResult("docx", extract_docx(file))
    if static_parser == "email":
        return ExtractionResult("email", extract_email(file))
    if ext == ".zip":
        inner = _sniff_zip(file)
        if inner == "docx":
            return ExtractionResult("docx", extract_docx(file))
        raise UnsupportedFormat(
            f"ZIP contents look like '{inner}'. Only .docx inside .zip is supported."
        )
    if ext in TEXT_EXTENSIONS:
        text = read_text(path)
        mapped = omics_adapter.parse(text)
        structure = mapped.source
        if mapped.kind != "other":
            structure["__meta"] = {
                "adapter_id": omics_adapter.describe(),
                "parser_id": mapped.provenance["parser_id"],
                "parser_version": mapped.provenance["parser_version"],
                "dataset_kind": mapped.kind,
            }
            return ExtractionResult(structure["kind"], text, structure)
        return ExtractionResult("text", text, None)
    return ExtractionResult("text", read_text(path))
    return ExtractionResult("text", read_text(path))


def main() -> None:
    """CLI smoke test: python -m app.services.extraction <file>"""
    import json
    import sys

    result = extract_text(sys.argv[1])
    print(json.dumps({"kind": result.kind, "structure": result.structure}, indent=2))
    if result.text:
        print("\n--- text preview ---")
        print("\n".join(result.text.splitlines()[:10]))


if __name__ == "__main__":
    main()