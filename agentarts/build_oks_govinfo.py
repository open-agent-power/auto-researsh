"""Emit the exact three sandbox node programs and two OKS demo queries."""

import argparse
from base64 import b64encode
from copy import deepcopy
import json
from pathlib import Path
import zlib

from oks_govinfo_nodes import counts, wire


def build(payload, output):
    text = payload["section_csv"]
    counts(text)
    output.mkdir()
    positive = {"section": "19.01", "question": payload["question"],
                "library_context": json.loads(payload["library_context"])}
    negative = deepcopy(positive)
    negative["section"] = "19.02"
    negative["question"] = negative["question"].replace("19.01", "19.02")
    for name, data in (("positive", positive), ("negative", negative)):
        (output / f"{name}-query.json").write_text(wire(data), encoding="utf-8")

    common = Path(__file__).with_name("oks_govinfo_nodes.py").read_text(encoding="utf-8")
    lookup = common.split("\ndef counts", 1)[0]
    (output / "lookup-node.py").write_text(lookup + "\n\ndef main(args):\n    return lookup(args)\n", encoding="utf-8")
    compressed = b64encode(zlib.compress(text.encode("utf-8"))).decode("ascii")
    for node, function in (("audit", "audit"), ("followup", "follow_up")):
        main = ("\n\nimport base64\nimport zlib\n\ndef main(args):\n"
                f"    data = zlib.decompress(base64.b64decode({compressed!r})).decode('utf-8')\n"
                f"    return {function}(args, data)\n")
        (output / f"{node}-node.py").write_text(common + main, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(json.loads(args.input.read_text(encoding="utf-8")), args.out)
