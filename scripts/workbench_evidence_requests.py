"""Preserve request identity when registering local evaluation evidence."""

import base64
import json


def encode(raw):
    return base64.b64encode(raw).decode("ascii")


def save(path, data):
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, indent=2, ensure_ascii=False)
        output.write("\n")
    return data


def request(root, project, name, **fields):
    path = root / (name + ".json")
    state = project.status()
    immutable = {"request_id": name, "project_id": state["id"], **fields}
    if path.exists():
        body = json.loads(path.read_bytes())
        if {key: value for key, value in body.items() if key != "expected_state_version"} != immutable:
            raise ValueError(f"The original request differs: {name}")
        return body
    return save(path, {**immutable, "expected_state_version": state["state_version"]})


def source(name, filename, raw, location, note):
    return {"id": name, "file_name": filename, "bytes_base64": encode(raw),
            "url": location, "media_type": "text/plain", "license_note": note}


def selection(name, source_id, start, end, claim):
    return {"id": name, "source_id": source_id,
            "locator": {"kind": "text_lines", "value": str(start) if start == end else f"{start}-{end}"}, "claim": claim}
