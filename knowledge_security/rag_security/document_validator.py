import csv
import io
import json
import multiprocessing
import time
import unicodedata
import zipfile
from hashlib import sha256
from pathlib import PurePath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .contracts import Document


class ParserLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    max_bytes: int = Field(default=2_000_000, gt=0, le=20_000_000)
    max_characters: int = Field(default=200_000, gt=0, le=1_000_000)
    max_pages: int = Field(default=50, gt=0, le=500)
    max_entries: int = Field(default=100, gt=0, le=1000)
    max_expanded_bytes: int = Field(default=8_000_000, gt=0, le=50_000_000)
    timeout_seconds: float = Field(default=5, gt=0, le=30)
    memory_bytes: int = Field(default=256_000_000, ge=32_000_000, le=1_000_000_000)


class ValidationReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    valid: bool
    code: str
    format: str
    byte_count: int
    raw_sha256: str
    fingerprint: str | None = None
    character_count: int = 0
    units: int = 0
    normalization_version: Literal["nfc-lf-v1"] = "nfc-lf-v1"


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_key")
        result[key] = value
    return result


def _parse(data: bytes, kind: str, limits: ParserLimits) -> tuple[str, int]:
    """Only called in an expendable worker. Never renders or executes content."""
    units = 1
    if kind == "pdf":
        from pypdf import PdfReader
        if not data.startswith(b"%PDF-"):
            raise ValueError("type_mismatch")
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ValueError("encrypted_document")
        units = len(reader.pages)
        if units > limits.max_pages:
            raise ValueError("page_limit")
        # No actions, attachments or annotations are evaluated or fetched.
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    elif kind == "docx":
        from defusedxml import ElementTree
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > limits.max_entries or sum(i.file_size for i in entries) > limits.max_expanded_bytes:
                raise ValueError("archive_limit")
            names = [i.filename for i in entries]
            if len(set(names)) != len(names) or "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise ValueError("invalid_docx")
            for entry in entries:
                if entry.flag_bits & 1 or ".." in entry.filename.split("/") or entry.filename.startswith("/"):
                    raise ValueError("invalid_archive")
                if "vbaproject" in entry.filename.lower() or "embeddings/" in entry.filename.lower():
                    raise ValueError("active_content")
                if entry.filename.endswith(".xml") or entry.filename.endswith(".rels"):
                    root = ElementTree.fromstring(archive.read(entry), forbid_dtd=True)
                    if any(node.attrib.get("TargetMode") == "External" for node in root.iter()):
                        raise ValueError("external_relationship")
            types = archive.read("[Content_Types].xml")
            if b"macroEnabled" in types or b"wordprocessingml.document.main+xml" not in types:
                raise ValueError("invalid_docx")
            root = ElementTree.fromstring(archive.read("word/document.xml"), forbid_dtd=True)
            ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            if root.tag != ns + "document":
                raise ValueError("invalid_docx")
            paragraphs = ["".join(n.text or "" for n in p.iter(ns + "t")) for p in root.iter(ns + "p")]
            units = len(paragraphs)
            text = "\n".join(paragraphs)
    else:
        text = data.decode("utf-8-sig", errors="strict")
        if any(ord(c) < 32 and c not in "\r\n\t" for c in text):
            raise ValueError("binary_content")
        if text.startswith("%PDF-") or data.startswith(b"PK\x03\x04"):
            raise ValueError("type_mismatch")
        if kind == "json":
            obj = json.loads(text, object_pairs_hook=_unique, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid_number")))
            if not isinstance(obj, (dict, list)):
                raise ValueError("invalid_schema")
            text = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        elif kind == "csv":
            rows = list(csv.reader(io.StringIO(text), strict=True))
            if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
                raise ValueError("inconsistent_columns")
            units = len(rows)
            # Formula-like cells stay inert text and are never spreadsheet-executed.
            stream = io.StringIO(newline="")
            csv.writer(stream, lineterminator="\n").writerows(rows)
            text = stream.getvalue()
        elif kind == "html":
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(text, "html.parser")
            if soup.find() is None:
                raise ValueError("invalid_html")
            for node in soup.find_all(["script", "style", "iframe", "object", "embed", "template"]):
                node.decompose()
            text = soup.get_text(separator=" ", strip=True)
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    if not text.strip() or len(text) > limits.max_characters:
        raise ValueError("content_limit")
    return text, units


def _worker(connection, data, kind, limits):
    import logging
    logging.disable(logging.CRITICAL)
    try:
        text, units = _parse(data, kind, limits)
        connection.send((True, text, units))
    except ImportError:
        connection.send((False, "parser_unavailable", 0))
    except Exception:
        connection.send((False, "invalid_document", 0))
    finally:
        connection.close()


def validate_document(filename: str, data: bytes, limits: ParserLimits | None = None) -> tuple[ValidationReport, str | None]:
    """Return normalized text separately: reports never contain source content."""
    limits = limits or ParserLimits()
    kind = PurePath(filename).suffix.lower().lstrip(".")
    kind = {"md": "markdown", "htm": "html"}.get(kind, kind)
    base = dict(format=kind, byte_count=len(data), raw_sha256=sha256(data).hexdigest())
    def failed(code):
        return ValidationReport(valid=False, code=code, **base), None
    if kind not in {"txt", "pdf", "docx", "markdown", "json", "csv", "html"}:
        return failed("unsupported_format")
    if not data or len(data) > limits.max_bytes:
        return failed("size_limit")
    import psutil
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_worker, args=(child, data, kind, limits), daemon=True)
    try:
        process.start()
        child.close()
        deadline = time.monotonic() + limits.timeout_seconds
        while not parent.poll(0.01):
            if time.monotonic() >= deadline:
                return failed("parser_timeout")
            if not process.is_alive():
                return failed("parser_failed")
            if psutil.Process(process.pid).memory_info().rss > limits.memory_bytes:
                return failed("memory_limit")
        ok, text, units = parent.recv()
        if not ok:
            return failed(text)
        return ValidationReport(valid=True, code="validated", fingerprint=sha256(text.encode()).hexdigest(), character_count=len(text), units=units, **base), text
    except Exception:
        return failed("parser_failed")
    finally:
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            process.join(timeout=1)
            if process.is_alive():
                process.kill()
                process.join()
        parent.close()
        child.close()


def valid_context(documents: tuple[Document, ...]) -> bool:
    return sum(len(d.text) for d in documents) <= 32768 and all(
        d.text.strip() and not any(ord(c) < 32 and c not in "\n\t\r" for c in d.text) for d in documents
    )
