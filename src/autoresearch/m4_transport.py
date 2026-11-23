"""Bounded lossless transport for two locally reviewed M4 Hourly source packets."""

import base64
from gzip import GzipFile
from hashlib import sha256
from io import BytesIO
import re
import zlib

from . import m4_hourly_adapter as m4
from .contracts import ResearchError


ENCODING = "m4-hourly-gzip-base64-v1"
MAX_COMPRESSED_BYTES = 8 * 1024 * 1024
MAX_EXPANDED_BYTES = 16_000_000
MAX_BASE64_CHARS = 4 * ((MAX_COMPRESSED_BYTES + 2) // 3)
REVIEWED = {
    "47c2c808cb8c34f9d596286cdfdcac90a5a5999327a64904ec5227b062b785f3": (
        "esrnn118", 14_112_154, "51d5b65b0d43b531e80eac39976e16f64d2756bf32b375052da1285014e5c58d"),
    "51a18001a9da8c7c0d448715a02caa2760e3539ebdcc11e110fd76eb8bccd7c2": (
        "fforma245", 14_291_720, "3bab6415ee1d364e84a6b0f0b57c80975d7eceb32422bf04a1155aa54e7fdb3b"),
}
_SOURCE_FIELDS = {"encoding", "sha256", "gzip_sha256", "packet_base64"}


def _require(condition, code, message):
    if not condition:
        raise ResearchError(code, message)


def _hex_digest(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _digest(raw):
    return sha256(raw).hexdigest()


def _reviewed(raw_digest):
    _require(_hex_digest(raw_digest), "INVALID_SOURCE", "Use a lowercase SHA-256 for the original source.")
    _require(raw_digest in REVIEWED, "UNREVIEWED_SOURCE", "Only two reviewed M4 Hourly source byte identities are eligible.")
    return REVIEWED[raw_digest]


def _gzip(raw):
    destination = BytesIO()
    # Unlike gzip.compress(mtime=0) in some Python versions, GzipFile emits
    # a fixed OS byte (255). DEFLATE can still differ between zlib versions.
    with GzipFile(filename="", mode="wb", compresslevel=6, fileobj=destination, mtime=0) as stream:
        stream.write(raw)
    return destination.getvalue()


def pack(raw):
    """Wrap exact reviewed JSON bytes for local research-start transport."""
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_EXPANDED_BYTES,
             "SOURCE_TOO_LARGE", "The sealed source is empty or exceeds the native byte limit.")
    raw_digest = _digest(raw)
    _, expected_bytes, _ = _reviewed(raw_digest)
    _require(len(raw) == expected_bytes, "EVIDENCE_CHANGED", "The original source length differs.")
    compressed = _gzip(raw)
    _require(len(compressed) <= MAX_COMPRESSED_BYTES, "SOURCE_TOO_LARGE", "Compressed source exceeds 8 MiB.")
    return {"encoding": ENCODING, "sha256": raw_digest, "gzip_sha256": _digest(compressed),
            "packet_base64": base64.b64encode(compressed).decode("ascii")}


def _inflate_single_member(compressed, limit):
    stream = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        raw = stream.decompress(compressed, limit + 1)
    except zlib.error:
        raise ResearchError("INVALID_GZIP", "Invalid gzip member or checksum.") from None
    _require(len(raw) <= limit and not stream.unconsumed_tail,
             "SOURCE_TOO_LARGE", "Gzip expands beyond the reviewed source length.")
    _require(stream.eof and not stream.unused_data,
             "INVALID_GZIP", "Use one complete gzip member without trailing bytes.")
    return raw


def unpack(source):
    """Return the unchanged, native-validated M4 source bytes and enforce one gzip member."""
    _require(type(source) is dict and set(source) == _SOURCE_FIELDS and source["encoding"] == ENCODING,
             "INVALID_SOURCE", "Use the reviewed M4 gzip source descriptor.")
    arm, expected_bytes, expected_snapshot = _reviewed(source["sha256"])
    encoded = source["packet_base64"]
    _require(_hex_digest(source["gzip_sha256"]) and type(encoded) is str and 0 < len(encoded) <= MAX_BASE64_CHARS,
             "INVALID_SOURCE", "Provide bounded base64 and a lowercase gzip SHA-256.")
    try:
        compressed = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise ResearchError("INVALID_SOURCE", "Use strict base64 for the gzip member.") from None
    _require(0 < len(compressed) <= MAX_COMPRESSED_BYTES, "SOURCE_TOO_LARGE", "Compressed source exceeds 8 MiB.")
    _require(base64.b64encode(compressed).decode("ascii") == encoded,
             "INVALID_SOURCE", "Use canonical base64 for the gzip member.")
    _require(_digest(compressed) == source["gzip_sha256"], "EVIDENCE_CHANGED", "The compressed source digest differs.")
    raw = _inflate_single_member(compressed, min(expected_bytes, MAX_EXPANDED_BYTES))
    _require(len(raw) == expected_bytes and _digest(raw) == source["sha256"],
             "EVIDENCE_CHANGED", "The original source bytes differ from the reviewed packet.")
    payload = m4.load_source(raw)
    _require(payload["snapshot_sha256"] == expected_snapshot and payload["scope"]["arm"] == arm,
             "EVIDENCE_CHANGED", "The reviewed M4 arm or native snapshot differs.")
    return raw
