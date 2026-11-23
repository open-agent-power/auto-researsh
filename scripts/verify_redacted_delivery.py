#!/usr/bin/env python3
"""Verify a redacted P4 handoff ZIP against independently obtained SHA-256s."""

import argparse
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re
import stat
import sys
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile


MANIFEST = "MANIFEST.json"
NAME = re.compile(r"(?:README\.txt|docs/[a-z0-9][a-z0-9-]*\.md|evidence/[a-z0-9][a-z0-9-]*\.json|visual/[a-z0-9][a-z0-9-]*\.(?:png|mp4))")
SHA256 = re.compile(r"[a-f0-9]{64}")
MIB = 1024 * 1024
MAX_ZIP = 64 * MIB
MAX_EXPANDED = 128 * MIB
MAX_TEXT = 2 * MIB
MAX_FILES = 128
LOCAL_PATH = re.compile(r"(?i)(?:/(?:workspace|home|users|mnt/data|root)/|(?<![a-z0-9+.-])[a-z]:[\\/])")
CREDENTIALS = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
    r"|\b(?:sk-)[A-Za-z0-9_-]{20,}\b"
    r"|\b(?:gh[pousr]_|github_pat_|xox[baprs]-)[A-Za-z0-9_-]{18,}\b"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
    r"|\bBearer[ \t]+[A-Za-z0-9_./+=-]{24,}\b"
    r"""|\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)\s*[:=]\s*["']?[A-Za-z0-9_./+=-]{16,}"""
    r"|https?://[^\s/@:]+:[^\s/@]+@",
    re.IGNORECASE,
)
RAW_KEYS = {"bytes_base64", "data_base64", "packet_base64", "raw_base64", "file_base64", "submission_base64"}
SECRET_KEYS = {"access_token", "api_key", "authorization", "client_secret", "cookie", "csrf_token", "password", "private_key", "secret_key"}
REDACTED = ("", "redacted", "[redacted]", "<redacted>")


class VerificationError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def digest(stream):
    value = sha256()
    while part := stream.read(MIB):
        value.update(part)
    return value.hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate member in JSON")
        result[key] = value
    return result


def strict_json(raw):
    def reject_constant(_):
        raise VerificationError("Non-finite JSON number")

    def finite_float(text):
        value = float(text)
        require(isfinite(value), "Non-finite JSON number")
        return value

    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant, parse_float=finite_float)


def text_findings(raw, is_json):
    value = raw.decode("utf-8")
    findings = set()
    if LOCAL_PATH.search(value):
        findings.add("machine_local_path")
    if CREDENTIALS.search(value):
        findings.add("credential_pattern")
    if is_json:
        queue = [strict_json(value)]
        while queue:
            item = queue.pop()
            if isinstance(item, list):
                queue.extend(item)
            elif isinstance(item, dict):
                for key, content in item.items():
                    label = key.lower().replace("-", "_")
                    if label in RAW_KEYS:
                        findings.add("embedded_raw_input")
                    if label in SECRET_KEYS and isinstance(content, str) and content.lower() not in REDACTED:
                        findings.add("credential_field")
                    queue.append(content)
            elif isinstance(item, str):
                if LOCAL_PATH.search(item):
                    findings.add("machine_local_path")
                if CREDENTIALS.search(item):
                    findings.add("credential_pattern")
    return sorted(findings)


def validate_info(info):
    name = info.filename
    require(info.orig_filename == name and (name == MANIFEST or NAME.fullmatch(name)), "Disallowed archive member name")
    require(not info.is_dir() and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG),
            "Archive members must be regular files")
    require(info.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not (info.flag_bits & 1),
            "Archive members must use unencrypted store or deflate")
    require(not info.comment and not info.extra, "Unexpected member metadata")
    limit = MAX_TEXT if name.endswith((".json", ".md", ".txt")) else MAX_ZIP
    require(0 < info.file_size <= limit, "Archive member exceeds its permitted size")


def verify(archive, expected_zip, expected_manifest):
    require(SHA256.fullmatch(expected_zip) and SHA256.fullmatch(expected_manifest), "Supply two lowercase SHA-256 digests")
    require(not archive.is_symlink() and archive.is_file() and archive.stat().st_size <= MAX_ZIP,
            "A bounded regular ZIP file is required")
    with archive.open("rb") as stream:
        require(digest(stream) == expected_zip, "Archive SHA-256 mismatch")
        stream.seek(0)
        with ZipFile(stream) as content:
            entries = content.infolist()
            require(not content.comment and 1 < len(entries) <= MAX_FILES, "Unexpected archive comment or file count")
            require(sum(info.file_size for info in entries) <= MAX_EXPANDED, "Expanded archive exceeds its permitted size")
            names = [entry.filename for entry in entries]
            require(len({name.lower() for name in names}) == len(names), "Duplicate archive member name")
            for entry in entries:
                validate_info(entry)
            require(MANIFEST in names, "Missing MANIFEST.json")
            sealed = content.read(MANIFEST)
            require(sha256(sealed).hexdigest() == expected_manifest, "Manifest SHA-256 mismatch")
            manifest = strict_json(sealed)
            require(type(manifest) is dict and set(manifest) == set(names) - {MANIFEST}, "Manifest file set differs from ZIP")
            findings = {}
            media = []
            for name, identity in sorted(manifest.items()):
                require(type(identity) is dict and set(identity) == {"bytes", "sha256"}
                        and type(identity["bytes"]) is int and type(identity["sha256"]) is str
                        and SHA256.fullmatch(identity["sha256"]), "Malformed manifest member identity")
                info = content.getinfo(name)
                require(identity["bytes"] == info.file_size, "Manifest length mismatch: " + name)
                with content.open(name) as member:
                    require(digest(member) == identity["sha256"], "Manifest hash mismatch: " + name)
                if name.startswith("visual/"):
                    with content.open(name) as member:
                        header = member.read(12)
                    signature = b"\x89PNG\r\n\x1a\n"
                    valid = header.startswith(signature) if name.endswith(".png") else header[4:8] == b"ftyp"
                    require(valid, "Media header mismatch: " + name)
                    media.append(name)
                else:
                    issues = text_findings(content.read(name), name.endswith(".json"))
                    if issues:
                        findings[name] = issues
    return {
        "archive_sha256": expected_zip,
        "manifest_sha256": expected_manifest,
        "verified_payload_files": len(manifest),
        "text_findings": findings,
        "media_requiring_visual_review": media,
        "text_screening_passed": not findings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--archive-sha256", required=True)
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args()
    try:
        result = verify(args.archive, args.archive_sha256, args.manifest_sha256)
    except VerificationError as error:
        print(json.dumps({"verified": False, "error": str(error)}, ensure_ascii=False))
        return 2
    except (OSError, BadZipFile, UnicodeDecodeError, ValueError, RuntimeError, RecursionError) as error:
        print(json.dumps({"verified": False, "error": type(error).__name__}))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if result["text_findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
