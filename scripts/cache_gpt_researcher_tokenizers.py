"""Prepare the exact tiktoken caches from local ByteLevel tokenizer JSONs."""

import argparse
from base64 import b64encode
from hashlib import sha1, sha256
import json
from pathlib import Path


ENCODINGS = {
    "cl100k_base": (100256, "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"),
    "o200k_base": (199998, "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"),
}


def decode_bytes():
    visible = list(range(33, 127)) + list(range(161, 173)) + list(range(174, 256))
    extra = [byte for byte in range(256) if byte not in visible]
    return {chr(code): byte for code, byte in zip([*visible, *range(256, 256 + len(extra))], [*visible, *extra], strict=True)}


def prepare(name, path):
    count, expected = ENCODINGS[name]
    alphabet = decode_bytes()
    vocabulary = json.loads(path.read_bytes())["model"]["vocab"]
    ranks = sorted((rank, token) for token, rank in vocabulary.items() if type(rank) is int and rank < count)
    if [rank for rank, _ in ranks] != list(range(count)):
        raise ValueError(f"{name} has missing or duplicated mergeable ranks.")
    entries = (b64encode(bytes(alphabet[char] for char in token)) + b" " + str(rank).encode("ascii") + b"\n"
               for rank, token in ranks)
    contents = b"".join(entries)
    if sha256(contents).hexdigest() != expected:
        raise ValueError(f"{name} does not match the installed tokenizer's expected rank-file SHA-256.")
    key = sha1(f"https://openaipublic.blob.core.windows.net/encodings/{name}.tiktoken".encode("ascii")).hexdigest()
    return key, contents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cl100k", type=Path, required=True)
    parser.add_argument("--o200k", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    caches = {name: prepare(name, path) for name, path in (("cl100k_base", args.cl100k), ("o200k_base", args.o200k))}
    args.output.mkdir(parents=True, exist_ok=True)
    for name, (key, contents) in caches.items():
        target = args.output / key
        if target.exists():
            if target.read_bytes() != contents:
                raise ValueError(f"Refusing to replace the original {name} cache file.")
        else:
            with target.open("xb") as stream:
                stream.write(contents)
        print(f"{name} {sha256(contents).hexdigest()}")


if __name__ == "__main__":
    main()
