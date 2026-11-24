"""Acquire pinned public originals through the same bounded library intake journal."""

from contextlib import contextmanager
import csv
from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from io import StringIO
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from ssl import create_default_context
from tempfile import TemporaryDirectory
from threading import Timer
from urllib.parse import urlsplit
from xml.etree import ElementTree

from . import tabular_quality_adapter as tabular, uci_auto_mpg as uci
from .contracts import ResearchError, canonical, identifier
from .research_project import require, safe_path, write_bytes_once
from .research_recipe import parse_json
from .source_evidence_adapter import _guard_path, _read_file


ENTRY_ID = "govinfo-title17-19-01"
ARCHIVE_HOST = "www.govinfo.gov"
ARCHIVE_PATH = "/bulkdata/CFR/2025/title-17/CFR-2025-title17-vol1.xml"
URL = f"https://{ARCHIVE_HOST}{ARCHIVE_PATH}"
ARCHIVE_SHA256 = "21fee0a14def642be08efa12d6a35dc3fb36bd606c73379b9b2600f5fda3e897"
ARCHIVE_BYTES = 5_240_411
EXCERPT_SHA256 = "87029bf61f5d31cb0f9d9f5205734ec2941efa182934ceb4484cb8a006a1a1c6"
PACKET_SHA256 = "2f49b8acb9631afe62a85fcc37ccfac4d01b5d3160be8511c3385a9d089fede6"
RECEIPT_SCHEMA = "govinfo-public-acquisition-v1"
ACCESS = "Public annual GovInfo CFR XML; projection limited to the approved section heading and XML structure."
FILES = {"archive_path": "material/title17.xml", "raw_path": "raw/section-19-01.md",
         "native_packet_path": "material/native-packet.json"}
ATTEMPT_TIMEOUT = 20
_JOURNAL_LIMIT = 4096
_FAILURES = {
    "GOVINFO_PUBLIC_HTTP_ERROR": "GovInfo did not return the exact annual archive as HTTP 200 XML.",
    "GOVINFO_PUBLIC_FETCH_UNKNOWN": "No complete official response is recorded. The original acquisition will not be sent again.",
    "GOVINFO_PUBLIC_ARCHIVE_MISMATCH": "The GovInfo archive differs from the approved byte identity.",
    "GOVINFO_PUBLIC_EGRESS_INVALID": "A configured GovInfo HTTPS proxy must be an unauthenticated transport endpoint.",
}
_UCI_RECEIPT_SCHEMA = "uci-auto-mpg-public-acquisition-v1"
_UCI_ACCESS = "UCI Auto MPG public archive, DOI 10.24432/C5859H; fixed reviewed data and names members."


@dataclass(frozen=True)
class _Archive:
    provider: str
    entry: str
    url: str
    sha256: str
    byte_count: int
    suffix: str
    response_types: frozenset
    cache_parts: tuple[str, ...]

    def code(self, suffix):
        return f"{self.provider}_PUBLIC_{suffix}"

    def message(self, suffix):
        if self.provider == "GOVINFO":
            return _FAILURES[self.code(suffix)]
        return {
            "HTTP_ERROR": "UCI did not return the fixed archive as HTTP 200.",
            "FETCH_UNKNOWN": "No complete UCI archive is recorded. The original acquisition will not be sent again.",
            "ARCHIVE_MISMATCH": "The UCI Auto MPG archive differs from the approved byte identity.",
            "EGRESS_INVALID": "A configured UCI HTTPS proxy must be an unauthenticated transport endpoint.",
        }[suffix]


def _govinfo_archive():
    return _Archive("GOVINFO", ENTRY_ID, URL, ARCHIVE_SHA256, ARCHIVE_BYTES, ".xml",
                    frozenset({"text/xml", "application/xml"}), ("govinfo-public-cache",))


def _uci_archive():
    return _Archive("UCI", uci.ENTRY_ID, uci.URL, uci.ARCHIVE_SHA256, uci.ARCHIVE_BYTES, ".zip",
                    frozenset({"", "application/zip", "application/octet-stream", "application/x-zip-compressed"}),
                    ("public-intake-cache", "uci-auto-mpg"))


def _digest(raw):
    return sha256(raw).hexdigest()


def supported(entry_id, entry):
    return (entry_id == ENTRY_ID and tuple(getattr(entry, field, None) for field in ("edition", "title", "volume", "section"))
            == (2025, 17, 1, "19.01")
            and entry.archive_url == URL and entry.archive_sha256 == ARCHIVE_SHA256
            and entry.raw_sha256 == EXCERPT_SHA256 and entry.native_packet_sha256 == PACKET_SHA256
            and all(getattr(entry, field) == path for field, path in FILES.items()))


def supports_uci(entry_id, entry):
    return entry_id == uci.ENTRY_ID and isinstance(entry, uci.Entry) and uci.configured(entry)


def _archive(raw, profile=None):
    profile = _govinfo_archive() if profile is None else profile
    require(len(raw) == profile.byte_count and _digest(raw) == profile.sha256,
            profile.code("ARCHIVE_MISMATCH"), profile.message("ARCHIVE_MISMATCH"))
    return raw


def _existing(path, limit, expected_sha256=None):
    try:
        raw = _read_file(path, limit)
    except FileNotFoundError:
        return None
    require(expected_sha256 is None or _digest(raw) == expected_sha256,
            "GOVINFO_PUBLIC_ASSET_CHANGED", "An existing GovInfo asset differs from its pin. Check the approved local directory.")
    return raw


def _directory(path, *, private=False):
    safe_path(path).mkdir(mode=0o700, exist_ok=True)
    info = _guard_path(path, directory=True)
    require(info.st_uid == os.getuid() and not info.st_mode & (0o077 if private else 0o022),
            "GOVINFO_PUBLIC_UNSAFE_CACHE", "The public acquisition directory needs owner-controlled permissions.")
    return path


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _publish(path, raw):
    write_bytes_once(path, raw)
    _sync_directory(path.parent)


def _record(path, value):
    _publish(path, canonical(value).encode())


@contextmanager
def _locked(folder, name=".govinfo-public.lock"):
    import fcntl

    path = safe_path(folder / name)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid() and not info.st_mode & 0o077,
                "GOVINFO_PUBLIC_UNSAFE_CACHE", "The public acquisition lock must remain owner-controlled.")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def _read_record(path, *, code="GOVINFO_PUBLIC_ASSET_CHANGED"):
    raw = _existing(path, _JOURNAL_LIMIT)
    return parse_json(raw, maximum=_JOURNAL_LIMIT, code=code) if raw is not None else None


def _text(node):
    return " ".join("".join(node.itertext()).split()) if node is not None else ""


def _derive(archive, cache):
    # Validate the complete pinned bytes before passing them to an XML parser.
    document = ElementTree.fromstring(_archive(archive))
    title_path = "./FMTR/TITLEPG/"
    require(document.tag == "CFRDOC" and _text(document.find(title_path + "TITLENUM")) == "Title 17"
            and "2025" in _text(document.find(title_path + "DATE")),
            "GOVINFO_PUBLIC_ARCHIVE_MISMATCH", "The reviewed original is the 2025 annual Title 17 volume.")
    csv_text = StringIO()
    table = csv.writer(csv_text, lineterminator="\n")
    table.writerow(["section", "section_family", "paragraph_count", "table_count"])
    seen = set()
    heading = None
    for section in document.iter("SECTION"):
        number = _text(section.find("SECTNO"))
        require(number and number not in seen, "GOVINFO_PUBLIC_ARCHIVE_MISMATCH", "Missing or duplicate section identity.")
        seen.add(number)
        table.writerow([number, number.split(".", 1)[0], len(section.findall("P")), len(section.findall("GPOTABLE"))])
        if number == "§ 19.01":
            heading = _text(section.find("SUBJECT")) or _text(section.find("RESERVED"))
    require(len(seen) == 757 and heading == "[Reserved]", "GOVINFO_PUBLIC_ARCHIVE_MISMATCH", "The reviewed section inventory or heading changed.")
    excerpt = f"# § 19.01 {heading}\n".encode()
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "section-metadata.csv",
            "dataset_label": "2025 GovInfo Title 17 volume 1 section metadata", "source_url": URL,
            "license_note": "GovInfo annual public CFR XML. Counts describe the original XML structure.",
            "sample_unit": "One SECTION element in the pinned annual XML.", "group_columns": ["section_family"],
            "key_columns": ["section"], "numeric_columns": ["paragraph_count", "table_count"], "target_column": None,
            "target_unit": None, "delimiter": ",", "missing_tokens": [""],
            "provenance": {"origin_sha256": ARCHIVE_SHA256, "description": "Section heading and direct paragraph/table counts."}}
    with TemporaryDirectory(prefix="derive-", dir=cache) as folder:
        derived = Path(folder)
        (derived / "spec.json").write_bytes(json.dumps(spec).encode())
        (derived / spec["file"]).write_bytes(csv_text.getvalue().encode())
        packet = canonical(tabular.capture_source(derived)).encode()
    require(_digest(excerpt) == EXCERPT_SHA256 and _digest(packet) == PACKET_SHA256,
            "GOVINFO_PUBLIC_ASSET_CHANGED", "The derived heading or section inventory differs from the approved result.")
    return excerpt, packet


def _request_archive(profile=None):
    # The transport receives no question, user path, query parameters or credentials.
    profile = _govinfo_archive() if profile is None else profile
    origin = urlsplit(profile.url)
    proxy = os.environ.get("HTTPS_PROXY")
    if proxy:
        try:
            endpoint = urlsplit(proxy)
            port = endpoint.port or 80
        except ValueError:
            raise ResearchError(profile.code("EGRESS_INVALID"), profile.message("EGRESS_INVALID")) from None
        require(endpoint.scheme == "http" and endpoint.hostname is not None and endpoint.username is None
                and endpoint.password is None and endpoint.path in ("", "/") and not endpoint.query and not endpoint.fragment,
                profile.code("EGRESS_INVALID"), profile.message("EGRESS_INVALID"))
        connection = HTTPSConnection(endpoint.hostname, port, timeout=ATTEMPT_TIMEOUT, context=create_default_context())
        connection.set_tunnel(origin.hostname, 443)
    else:
        connection = HTTPSConnection(origin.hostname, timeout=ATTEMPT_TIMEOUT, context=create_default_context())
    try:
        accept = "application/xml, text/xml" if profile.provider == "GOVINFO" else "application/zip, application/octet-stream"
        connection.request("GET", origin.path, headers={"Accept": accept, "Accept-Encoding": "identity"})
        response = connection.getresponse()
        content_type = response.headers.get_content_type() if response.headers.get("Content-Type") else ""
        declared_size = response.getheader("Content-Length")
        require(response.status == 200 and content_type in profile.response_types
                and response.getheader("Content-Encoding", "identity").lower() == "identity",
                profile.code("HTTP_ERROR"), profile.message("HTTP_ERROR"))
        require(declared_size is None or declared_size == str(profile.byte_count),
                profile.code("ARCHIVE_MISMATCH"), profile.message("ARCHIVE_MISMATCH"))
        return _archive(response.read(profile.byte_count + 1), profile)
    finally:
        connection.close()


def _worker(attempt, profile):
    # Bound an orphaned worker too, including DNS and slow bodies.
    deadline = Timer(ATTEMPT_TIMEOUT, lambda: os._exit(124))
    deadline.daemon = True
    deadline.start()
    try:
        _guard_path(attempt, directory=True)
        try:
            raw = _request_archive(profile)
        except ResearchError as error:
            _record(attempt / "failure.json", {"code": error.code})
        except (OSError, HTTPException):
            _record(attempt / "failure.json", {"code": profile.code("FETCH_UNKNOWN")})
        else:
            _publish(attempt / ("received" + profile.suffix), raw)
    finally:
        deadline.cancel()


def _dispatch(attempt, lock, *selector):
    env = {"PYTHONPATH": str(Path(__file__).resolve().parents[1]), "PYTHONUTF8": "1"}
    # These are administrator environment settings, with a fixed TLS origin inside any proxy tunnel.
    env.update({name: os.environ[name] for name in ("HTTPS_PROXY", "SSL_CERT_FILE") if name in os.environ})
    try:
        subprocess.run([sys.executable, "-B", "-m", __name__, str(attempt), *selector], env=env, timeout=ATTEMPT_TIMEOUT + 1,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       pass_fds=(lock,), check=False)
    except (OSError, subprocess.TimeoutExpired):
        # The intent survives an interrupted worker. Read the exact saved outcome below.
        pass


def _receipt(mode, profile=None):
    profile = _govinfo_archive() if profile is None else profile
    schema, raw_sha, packet_sha, access = ((RECEIPT_SCHEMA, EXCERPT_SHA256, PACKET_SHA256, ACCESS) if profile.provider == "GOVINFO"
                                           else (_UCI_RECEIPT_SCHEMA, uci.NAMES_SHA256, uci.PACKET_SHA256, _UCI_ACCESS))
    return {"schema_version": schema, "entry_id": profile.entry, "url": profile.url, "archive_sha256": profile.sha256,
            "archive_bytes": profile.byte_count, "raw_sha256": raw_sha, "native_packet_sha256": packet_sha,
            "mode": mode, "http_gets": int(mode == "official_http"), "access": access}


def _verified_volume_selection(resolution):
    from . import govinfo_volume_headings as volume
    # The acquisition journal binds the unchanged annual XML. Each section projection has its own digest.
    return resolution.get("schema_version") == volume.SCHEMA and volume.valid_selection(resolution)


def validate_receipt(receipt, resolution):
    """Bind an already accepted acquisition to source evidence without network or cache access."""
    mode = receipt.get("mode") if type(receipt) is dict else None
    source = resolution.get("source", {})
    profile = _uci_archive() if resolution.get("schema_version") == uci.SCHEMA else _govinfo_archive()
    require(mode in ("catalog", "cache", "official_http") and type(source) is dict
            and type(receipt.get("http_gets")) is int and receipt == _receipt(mode, profile)
            and resolution.get("entry_id") == profile.entry and source.get("archive_url") == profile.url
            and source.get("archive_sha256") == profile.sha256
            and (source.get("source_sha256") == receipt["raw_sha256"] or _verified_volume_selection(resolution))
            and source.get("native_packet_sha256") == receipt["native_packet_sha256"],
            "EVIDENCE_CHANGED", "The saved public acquisition differs from the approved source resolution.")


class PublicLibraryIntake:
    """One pinned archive acquisition under the original library authorization."""

    def __init__(self, root, *, request_id, request_sha256):
        identifier(request_id)
        require(type(request_sha256) is str and len(request_sha256) == 64
                and all(char in "0123456789abcdef" for char in request_sha256),
                "INVALID_REQUEST", "A bounded original request digest is required for public acquisition.")
        self.root = safe_path(Path(root).absolute())
        self.request_key = _digest(request_id.encode())
        self.request_sha256 = request_sha256

    @property
    def intent(self):
        # Existing GovInfo callers and journals retain exactly the initial fields.
        return self._intent(_govinfo_archive())

    def _intent(self, profile):
        return {"request_sha256": self.request_sha256, "entry_id": profile.entry, "archive_sha256": profile.sha256}

    def _bound_mode(self, profile):
        path = self.root.joinpath(*profile.cache_parts, self.request_key, "intent.json")
        previous = _read_record(path, code=profile.code("ASSET_CHANGED"))
        if previous is None:
            return None
        intent = self._intent(profile)
        require({key: previous.get(key) for key in intent} == intent and set(previous) == set(intent) | {"mode"}
                and previous["mode"] in ("catalog", "cache", "official_http"),
                "IDEMPOTENCY_CONFLICT", "Use the original public source and grant for this request ID.")
        return previous["mode"]

    def check_request_binding(self):
        """Check the same request even when a later submission omits public acquisition."""
        for profile in (_govinfo_archive(), _uci_archive()):
            self._bound_mode(profile)

    def __call__(self, catalog, entry_id, entry):
        if supports_uci(entry_id, entry):
            profile, other = _uci_archive(), _govinfo_archive()
            location = uci.ARCHIVE_PATH
        else:
            require(supported(entry_id, entry), "GOVINFO_PUBLIC_ENTRY_UNSUPPORTED", "Use an approved public catalog entry.")
            profile, other = _govinfo_archive(), _uci_archive()
            location = FILES["archive_path"]
        _directory(self.root)
        _directory(catalog.root)
        cache = self.root
        for part in profile.cache_parts:
            cache = _directory(cache / part, private=True)
        destination = safe_path(catalog.root / location)
        catalog_assets = _directory(destination.parent)
        # The manager mutex covers both providers. The catalog mutex also covers distinct managers sharing its files.
        lock_name = ".govinfo-public.lock" if profile.provider == "GOVINFO" else ".uci-auto-mpg-public.lock"
        with _locked(self.root, ".public-intake.lock"), _locked(catalog_assets, lock_name) as lock, _locked(cache, lock_name):
            require(self._bound_mode(other) is None, "IDEMPOTENCY_CONFLICT", "Use the original public entry for this acquisition ID.")
            return self._materialize(catalog.root, destination, cache, lock, profile)

    def _materialize(self, catalog_root, destination, cache, lock, profile):
        if profile.provider == "GOVINFO":
            excerpt_path = safe_path(catalog_root / FILES["raw_path"])
            packet_path = safe_path(catalog_root / FILES["native_packet_path"])
            _directory(excerpt_path.parent)
            existing_excerpt = _existing(excerpt_path, 60_000, EXCERPT_SHA256)
            existing_packet = _existing(packet_path, tabular.MAX_PACKET_BYTES, PACKET_SHA256)
        existing_archive = _existing(destination, profile.byte_count, profile.sha256)
        cache_archive = cache / ("archive" + profile.suffix)
        cached_archive = _existing(cache_archive, profile.byte_count, profile.sha256)
        attempt = _directory(cache / self.request_key, private=True)
        mode = self._bound_mode(profile)
        if mode is None:
            mode = "catalog" if existing_archive is not None else "cache" if cached_archive is not None else "official_http"
            _record(attempt / "intent.json", {**self._intent(profile), "mode": mode})
            if mode == "official_http":
                selector = (uci.ENTRY_ID,) if profile.provider == "UCI" else ()
                _dispatch(attempt, lock, *selector)
        failure = _read_record(attempt / "failure.json", code=profile.code("ASSET_CHANGED"))
        if failure is not None:
            codes = {profile.code(kind): kind for kind in ("HTTP_ERROR", "FETCH_UNKNOWN", "ARCHIVE_MISMATCH", "EGRESS_INVALID")}
            code = failure.get("code")
            require(set(failure) == {"code"} and code in codes,
                    profile.code("ASSET_CHANGED"), "The saved acquisition failure changed.")
            raise ResearchError(code, profile.message(codes[code]))
        final = _read_record(attempt / "receipt.json", code=profile.code("ASSET_CHANGED"))
        receipt = _receipt(mode, profile)
        require(final is None or final == receipt, profile.code("ASSET_CHANGED"), "The cached acquisition receipt changed.")
        if mode == "official_http" and final is None:
            archive = _existing(attempt / ("received" + profile.suffix), profile.byte_count, profile.sha256)
            require(archive is not None, profile.code("FETCH_UNKNOWN"), profile.message("FETCH_UNKNOWN"))
        else:
            archive = existing_archive or cached_archive
            require(archive is not None, profile.code("ASSET_CHANGED"), "The original verified public archive is missing.")
        archive = _archive(archive, profile)
        if profile.provider == "GOVINFO":
            if existing_excerpt is None or existing_packet is None:
                excerpt, packet = _derive(archive, cache)
            else:
                excerpt, packet = existing_excerpt, existing_packet
        _publish(cache_archive, archive)
        _publish(destination, archive)
        if profile.provider == "GOVINFO":
            _publish(packet_path, packet)
            _publish(excerpt_path, excerpt)
        if final is None:
            _record(attempt / "receipt.json", receipt)
        return receipt


# Keep the original internal callback name available for existing hosts and tests.
GovInfoPublicIntake = PublicLibraryIntake


if __name__ == "__main__":
    if len(sys.argv) == 2:
        _worker(Path(sys.argv[1]).absolute(), _govinfo_archive())
    elif len(sys.argv) == 3 and sys.argv[2] == uci.ENTRY_ID:
        _worker(Path(sys.argv[1]).absolute(), _uci_archive())
