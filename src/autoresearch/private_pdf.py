"""Bounded local text-layer extraction and exact original-page binding for private PDFs."""

from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
import os
import re
import subprocess
import sys

from .contracts import ResearchError


MAX_BYTES = 128 * 1024
MAX_PAGES = 16
MAX_EXCERPT_BYTES = 16 * 1024
MAX_WORKER_OUTPUT = 256 * 1024
TIMEOUT_SECONDS = 8
PARSER_VERSION = "6.21.4"
LOCATOR_KIND = "pdf_page"
_LOCATOR = re.compile(r"([1-9][0-9]?)(?::(0|[1-9][0-9]{0,5})-([1-9][0-9]{0,5}))?\Z")
_WORKER_ERRORS = {
    "PRIVATE_PDF_ENCRYPTED": "Use an unencrypted private PDF with a text layer.",
    "PRIVATE_PDF_PAGE_LIMIT": "The private PDF must contain one to sixteen physical pages.",
    "INVALID_LOCATOR": "The requested physical page is outside the document.",
    "PRIVATE_PDF_TEXT_LIMIT": "The bounded private PDF text extraction exceeds its output allowance.",
    "PRIVATE_PDF_INVALID": "The supplied PDF could not be parsed by the local text-layer reader.",
}

# The isolated worker receives only bounded PDF bytes on stdin and fixed integer limits.
# pypdf extracts the native text layer and does not run PDF actions or render pages.
_WORKER = r'''
import io,json,logging,resource,sys
class Rejected(Exception): pass
class Counter(logging.Handler):
    count = 0
    def emit(self, record): self.count += 1
counter=Counter()
logger=logging.getLogger('pypdf'); logger.handlers=[counter]; logger.propagate=False
wanted,max_bytes,max_pages,max_output=map(int,sys.argv[1:])
resource.setrlimit(resource.RLIMIT_AS,(384*1024*1024,384*1024*1024))
resource.setrlimit(resource.RLIMIT_CPU,(5,5))
try:
    from pypdf import PdfReader
    data=sys.stdin.buffer.read(max_bytes+1)
    if len(data)>max_bytes: raise Rejected('PRIVATE_PDF_INVALID')
    reader=PdfReader(io.BytesIO(data),strict=True)
    if reader.is_encrypted: raise Rejected('PRIVATE_PDF_ENCRYPTED')
    total=len(reader.pages)
    if not 1<=total<=max_pages: raise Rejected('PRIVATE_PDF_PAGE_LIMIT')
    if wanted>total: raise Rejected('INVALID_LOCATOR')
    pages=[]; size=0
    for page in (range(1,total+1) if wanted==0 else [wanted]):
        text=reader.pages[page-1].extract_text() or ''
        if not isinstance(text,str) or '\x00' in text: raise Rejected('PRIVATE_PDF_INVALID')
        size+=len(text.encode('utf-8'))
        if size>max_output: raise Rejected('PRIVATE_PDF_TEXT_LIMIT')
        pages.append({'number':page,'text':text})
    result={'total':total,'pages':pages,'warnings':min(counter.count,1000000)}
except Rejected as error: result={'code':str(error)}
except Exception: result={'code':'PRIVATE_PDF_INVALID'}
serialized=json.dumps(result,ensure_ascii=False,allow_nan=False).encode('utf-8')
if len(serialized)>max_output: serialized=b'{"code":"PRIVATE_PDF_TEXT_LIMIT"}'
sys.stdout.buffer.write(serialized)
'''


def _require(condition, code, message):
    if not condition:
        raise ResearchError(code, message)


def available():
    try:
        return os.name == "posix" and version("pypdf") == PARSER_VERSION
    except PackageNotFoundError:
        return False


def _require_pdf(raw):
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES and raw.startswith(b"%PDF-"),
             "INVALID_PROJECT_PRIVATE_PDF", "Use one genuine PDF file within the 128 KiB private intake limit.")


def read_bytes(encoded):
    """Decode canonical Base64 without passing an original path to the parser."""
    _require(type(encoded) is str and 0 < len(encoded) <= 4 * ((MAX_BYTES + 2) // 3),
             "SOURCE_TOO_LARGE", "The private PDF is limited to 128 KiB.")
    try:
        raw = b64decode(encoded, validate=True)
    except (Base64Error, ValueError):
        raise ResearchError("INVALID_PROJECT_PRIVATE_PDF", "Use standard Base64 PDF bytes.") from None
    _require(b64encode(raw).decode("ascii") == encoded, "INVALID_PROJECT_PRIVATE_PDF", "Use canonical Base64 PDF bytes.")
    _require_pdf(raw)
    return raw


def parse_locator(locator):
    """Return the one-based physical page and optional Unicode character interval."""
    _require(type(locator) is dict and set(locator) == {"kind", "value"} and locator["kind"] == LOCATOR_KIND
             and type(locator["value"]) is str and len(locator["value"]) <= 20,
             "INVALID_LOCATOR", "Use a physical PDF page or a single page with character offsets.")
    match = _LOCATOR.fullmatch(locator["value"])
    _require(match is not None, "INVALID_LOCATOR", "Use an exact PDF page N or N:start-end.")
    page = int(match[1])
    first = int(match[2]) if match[2] is not None else 0
    last = int(match[3]) if match[3] is not None else None
    _require(page <= MAX_PAGES and (last is None or first < last), "INVALID_LOCATOR", "Use an ordered range within a supported PDF page.")
    return page, first, last


@dataclass(frozen=True)
class Page:
    number: int
    total: int
    text: str
    warnings: int


@dataclass(frozen=True)
class Selection:
    locator: dict
    excerpt: bytes
    provenance: dict


def extract(raw, *, page=None):
    """Read one explicit page or the bounded text layer for local page ranking."""
    _require_pdf(raw)
    _require(page is None or type(page) is int and 1 <= page <= MAX_PAGES,
             "INVALID_LOCATOR", "Use a one-based physical PDF page within the allowed range.")
    _require(available(), "PRIVATE_PDF_PARSER_UNAVAILABLE", "Install the pinned local reports dependency for private PDF extraction.")
    args = (str(page or 0), str(MAX_BYTES), str(MAX_PAGES), str(MAX_WORKER_OUTPUT))
    try:
        child = subprocess.run([sys.executable, "-I", "-B", "-c", _WORKER, *args], input=raw,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=TIMEOUT_SECONDS,
                               env={"PYTHONUTF8": "1"}, check=False)
    except subprocess.TimeoutExpired:
        raise ResearchError("PRIVATE_PDF_TIMEOUT", "The private PDF reader exceeded its local time limit.") from None
    except OSError:
        raise ResearchError("PRIVATE_PDF_PARSER_UNAVAILABLE", "The private PDF reader could not be started.") from None
    _require(child.returncode == 0 and 0 < len(child.stdout) <= MAX_WORKER_OUTPUT, "PRIVATE_PDF_WORKER_FAILED",
             "The private PDF reader did not complete within its local limits.")
    try:
        data = json.loads(child.stdout)
    except (ValueError, UnicodeError, RecursionError):
        raise ResearchError("PRIVATE_PDF_WORKER_FAILED", "The private PDF reader returned an invalid response.") from None
    _require(type(data) is dict, "PRIVATE_PDF_WORKER_FAILED", "The private PDF reader returned an invalid response.")
    code = data.get("code")
    if set(data) == {"code"} and type(code) is str and code in _WORKER_ERRORS:
        raise ResearchError(code, _WORKER_ERRORS[code])
    total, rows, warnings = (data.get(k) for k in ("total", "pages", "warnings"))
    _require(set(data) == {"total", "pages", "warnings"} and type(total) is int and 1 <= total <= MAX_PAGES
             and type(warnings) is int and 0 <= warnings <= 1_000_000 and type(rows) is list
             and all(type(row) is dict and set(row) == {"number", "text"} and type(row["number"]) is int
                     and type(row["text"]) is str and "\x00" not in row["text"] for row in rows)
             and [row["number"] for row in rows] == ([page] if page is not None else list(range(1, total + 1))),
             "PRIVATE_PDF_WORKER_FAILED", "The reader did not return the expected physical PDF pages.")
    return tuple(Page(row["number"], total, row["text"], warnings) for row in rows)


def bind(page, locator):
    """Bind the captured text to the unchanged original PDF page coordinates."""
    number, start, end = parse_locator(locator)
    _require(number == page.number, "INVALID_LOCATOR", "The selected page and PDF text differ.")
    end = len(page.text) if end is None else end
    _require(bool(page.text.strip()), "EMPTY_PDF_PAGE", "The selected PDF page has no text layer. OCR was not performed.")
    _require(start < end <= len(page.text), "INVALID_LOCATOR", "The character range is outside the selected physical page.")
    excerpt = page.text[start:end].encode("utf-8")
    _require(bool(excerpt.strip()), "EMPTY_PDF_PAGE", "The selected PDF passage has no extracted text.")
    _require(len(excerpt) <= MAX_EXCERPT_BYTES, "SELECTION_TOO_LARGE", "Select a smaller physical PDF passage within the 16 KiB text limit.")
    provenance = {"page": number, "document_pages": page.total, "start_char": start, "end_char": end,
                  "page_text_sha256": sha256(page.text.encode("utf-8")).hexdigest(),
                  "selection_sha256": sha256(excerpt).hexdigest(),
                  "parser": {"package": "pypdf", "version": PARSER_VERSION, "warnings": page.warnings}}
    return Selection(dict(locator), excerpt, provenance)
