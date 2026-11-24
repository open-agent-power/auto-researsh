"""Fixed-origin public acquisition journal for the UCI energy directory."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from http.client import HTTPException, HTTPSConnection
import os
from pathlib import Path
import re
from ssl import create_default_context
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Timer
from urllib.parse import urlsplit

from . import govinfo_public_ingest as store, uci_topic_discovery as uci
from .contracts import ResearchError, identifier
from .research_project import require, safe_path
from .source_evidence_adapter import _guard_path


FOLDER = "public-uci-energy-directory"
MAX_GETS = 3
_ATTEMPT_TIMEOUT = 15
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_PART = re.compile(r"(?:directory|(?:publication|table)-[1-9][0-9]{0,5})\Z")


@dataclass(frozen=True)
class Target:
    name: str
    dataset_id: str = ""
    slug: str = ""

    def __post_init__(self):
        require((self.name == "directory" and self.dataset_id == self.slug == "")
                or (self.name in {"publication", "table"} and re.fullmatch(r"[1-9][0-9]{0,5}", self.dataset_id) is not None
                    and len(self.slug) <= 100 and uci._SLUG.fullmatch(self.slug) is not None),
                "UCI_DIRECTORY_TRANSPORT_INVALID", "The publisher target must come from the official directory row.")

    @property
    def key(self):
        return self.name + ("-" + self.dataset_id if self.dataset_id else "")

    @property
    def path(self):
        if self.name == "directory":
            return uci.DIRECTORY
        if self.name == "publication":
            return f"/dataset/{self.dataset_id}/{self.slug}"
        return f"/static/public/{self.dataset_id}/data.csv"

    @property
    def byte_limit(self):
        return uci.MAX_TABLE_BYTES if self.name == "table" else uci.MAX_PAGE_BYTES


def valid_grant(value):
    return (type(value) is dict and set(value) == {"source", "max_http_gets"} and value["source"] == uci.PROVIDER
            and type(value["max_http_gets"]) is int and 0 <= value["max_http_gets"] <= MAX_GETS)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _root(folder):
    return safe_path(Path(folder).absolute() / FOLDER)


def check_binding(folder, request_id, request_sha256):
    identifier(request_id)
    existing = store._read_record(_root(folder) / "requests" / uci.digest(request_id.encode()) / "binding.json",
                                  code="UCI_DIRECTORY_CACHE_CHANGED")
    require(existing is None or existing.get("request_sha256") == request_sha256, "IDEMPOTENCY_CONFLICT",
            "Use the original directory question and HTTP grant for this request ID.")


def _read(folder, target):
    record = store._read_record(folder / "response.json", code="UCI_DIRECTORY_CACHE_CHANGED")
    if record is None:
        return None
    raw = store._existing(folder / "original.bin", target.byte_limit)
    require(type(record) is dict and set(record) == {"url", "sha256", "bytes", "date", "recorded_at", "origin"}
            and record["url"] == uci.BASE + target.path and raw is not None and len(raw) == record["bytes"]
            and uci.digest(raw) == record["sha256"] and record["origin"] in {"host_snapshot", "official_http"},
            "UCI_DIRECTORY_CACHE_CHANGED", "The preserved publisher response differs from its acquisition receipt.")
    return raw, record


def _store(folder, target, raw, *, origin, date=None):
    record = {"url": uci.BASE + target.path, "sha256": uci.digest(raw), "bytes": len(raw), "date": date,
              "recorded_at": _now(), "origin": origin}
    store._publish(folder / "original.bin", raw)
    store._record(folder / "response.json", record)
    return record


def _publish_shared(folder, target, raw, record):
    destination = folder / target.key
    if not destination.exists():
        with TemporaryDirectory(prefix=".asset-", dir=folder) as name:
            staged = store._directory(Path(name) / target.key, private=True)
            store._publish(staged / "original.bin", raw)
            store._record(staged / "response.json", record)
            staged.rename(destination)
            store._sync_directory(folder)


def seed_directory(folder, raw, expected_sha256, *, date=None):
    """Install a host-verified official listing snapshot before starting a project."""
    require(type(expected_sha256) is str and _SHA.fullmatch(expected_sha256) and uci.digest(raw) == expected_sha256,
            "UCI_DIRECTORY_CACHE_CHANGED", "The installed listing differs from its recorded official hash.")
    uci.directory(raw)
    root = store._directory(_root(folder), private=True)
    assets = store._directory(root / "assets", private=True)
    target = Target("directory")
    with store._locked(root, ".uci-energy-directory.lock"):
        cached = _read(assets / target.key, target)
        if cached is not None:
            require(cached[0] == raw, "UCI_DIRECTORY_CACHE_CHANGED", "A different official listing is already installed.")
            return cached[1]
        record = {"url": uci.BASE + target.path, "sha256": expected_sha256, "bytes": len(raw), "date": date,
                  "recorded_at": _now(), "origin": "host_snapshot"}
        _publish_shared(assets, target, raw, record)
        return record


def _request(target):
    proxy = os.environ.get("HTTPS_PROXY")
    if proxy:
        try:
            transport = urlsplit(proxy)
            port = transport.port or 80
        except ValueError:
            raise ResearchError("UCI_DIRECTORY_EGRESS_INVALID", "The UCI HTTPS proxy configuration is invalid.") from None
        require(transport.scheme == "http" and transport.hostname and transport.username is None and transport.password is None
                and transport.path in ("", "/") and not transport.query and not transport.fragment,
                "UCI_DIRECTORY_EGRESS_INVALID", "Use a host-owned proxy without outbound credentials.")
        connection = HTTPSConnection(transport.hostname, port=port, timeout=_ATTEMPT_TIMEOUT, context=create_default_context())
        connection.set_tunnel(uci.HOST, 443)
    else:
        connection = HTTPSConnection(uci.HOST, timeout=_ATTEMPT_TIMEOUT, context=create_default_context())
    kinds = {"text/csv", "text/plain", "application/octet-stream"} if target.name == "table" else {"text/html"}
    try:
        connection.request("GET", target.path, headers={"Accept": ", ".join(sorted(kinds)), "Accept-Encoding": "identity"})
        response = connection.getresponse()
        kind = response.headers.get_content_type()
        declared = response.getheader("Content-Length")
        require(response.status == 200 and kind in kinds and response.getheader("Content-Encoding", "identity").lower() == "identity"
                and (declared is None or re.fullmatch(r"[1-9][0-9]{0,7}", declared) and int(declared) <= target.byte_limit),
                "UCI_DIRECTORY_HTTP_ERROR", "UCI did not return the approved resource with the expected response type or size.")
        raw = response.read(target.byte_limit + 1)
        require(0 < len(raw) <= target.byte_limit and (declared is None or len(raw) == int(declared)),
                "UCI_DIRECTORY_HTTP_ERROR", "The received UCI bytes differ from the stated response length.")
        date = response.getheader("Date")
        return raw, date if date is not None and len(date) <= 64 and date.isascii() else None
    finally:
        connection.close()


def _worker(folder, target):
    deadline = Timer(_ATTEMPT_TIMEOUT, lambda: os._exit(124))
    deadline.daemon = True
    deadline.start()
    try:
        _guard_path(folder, directory=True)
        try:
            raw, date = _request(target)
        except (OSError, HTTPException, ResearchError) as error:
            store._record(folder / "failure.json", {"code": getattr(error, "code", "UCI_DIRECTORY_FETCH_UNKNOWN")})
        else:
            _store(folder, target, raw, origin="official_http", date=date)
    finally:
        deadline.cancel()


def _dispatch(folder, target, lock):
    env = {"PYTHONPATH": str(Path(__file__).resolve().parents[1]), "PYTHONUTF8": "1"}
    env.update({name: os.environ[name] for name in ("HTTPS_PROXY", "SSL_CERT_FILE") if name in os.environ})
    command = [sys.executable, "-B", "-m", __name__, str(folder), target.name, target.dataset_id, target.slug]
    try:
        subprocess.run(command, env=env, timeout=_ATTEMPT_TIMEOUT + 1, pass_fds=(lock,), check=False,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        # An attempt is permanently bound before launch. A missing result is not automatically retried.
        pass


class _Acquisition:
    def __init__(self, assets, journal, max_gets, lock):
        self.assets = assets
        self.journal = journal
        self.max_gets = max_gets
        self.lock = lock

    def _identity(self, folder):
        return store._read_record(folder / "intent.json", code="UCI_DIRECTORY_CACHE_CHANGED")

    def usage(self):
        requests = []
        for entry in sorted(self.journal.iterdir()):
            if _PART.fullmatch(entry.name):
                intent = self._identity(entry)
                if intent:
                    requests.append({**intent, "response_recorded": (entry / "response.json").is_file()})
        return {"max_http_gets": self.max_gets, "http_gets": sum(r.get("mode") == "official_http" for r in requests),
                "requests": requests}

    def get(self, target, validate):
        folder = self.journal / target.key
        identity = self._identity(folder)
        expected = {"stage": target.name, "url": uci.BASE + target.path}
        if identity is not None:
            require(identity == {**expected, "mode": identity.get("mode")} and identity["mode"] in {"cache", "official_http"},
                    "UCI_DIRECTORY_CACHE_CHANGED", "The original publisher attempt belongs to another source.")
        else:
            cached = _read(self.assets / target.key, target)
            if cached is None:
                require(self.usage()["http_gets"] < self.max_gets, "UCI_DIRECTORY_GET_LIMIT", "The original public HTTPS GET allowance is exhausted.")
            store._directory(folder, private=True)
            mode = "cache" if cached is not None else "official_http"
            store._record(folder / "intent.json", {**expected, "mode": mode})
            if cached is not None:
                store._publish(folder / "original.bin", cached[0])
                store._record(folder / "response.json", cached[1])
            else:
                _dispatch(folder, target, self.lock)
        downloaded = _read(folder, target)
        if downloaded is None:
            failure = store._read_record(folder / "failure.json", code="UCI_DIRECTORY_CACHE_CHANGED") or {}
            raise ResearchError(failure.get("code", "UCI_DIRECTORY_FETCH_UNKNOWN"), "No verified original response is available for the saved HTTPS attempt.")
        raw, receipt = downloaded
        result = validate(raw)
        _publish_shared(self.assets, target, raw, receipt)
        return raw, receipt, result


@contextmanager
def acquire(folder, *, request_id, request_sha256, max_gets):
    identifier(request_id)
    require(type(request_sha256) is str and _SHA.fullmatch(request_sha256) and type(max_gets) is int and 0 <= max_gets <= MAX_GETS,
            "INVALID_REQUEST", "Use an exact original request fingerprint and bounded UCI GET allowance.")
    root = store._directory(_root(folder), private=True)
    assets = store._directory(root / "assets", private=True)
    requests = store._directory(root / "requests", private=True)
    with store._locked(root, ".uci-energy-directory.lock") as lock:
        journal = store._directory(requests / uci.digest(request_id.encode()), private=True)
        binding = {"request_sha256": request_sha256, "max_http_gets": max_gets}
        saved = store._read_record(journal / "binding.json", code="UCI_DIRECTORY_CACHE_CHANGED")
        require(saved is None or saved == binding, "IDEMPOTENCY_CONFLICT", "The original directory query or GET allowance changed.")
        if saved is None:
            store._record(journal / "binding.json", binding)
        yield _Acquisition(assets, journal, max_gets, lock)


if __name__ == "__main__":
    _worker(Path(sys.argv[1]), Target(*sys.argv[2:]))
