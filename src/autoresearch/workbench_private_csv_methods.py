"""Bind independently uploaded method notes to the native private CSV and original authorization."""
from . import method_registry as registry, project_private_oks as notes, workbench_private_csv as csv
from .contracts import fingerprint
from .research_project import require


def inputs(body):
    wire = body["project_private"]
    require(type(body["source"]) is dict and body["source"].get("encoding") == csv.ENCODING and body["evidence"] is None
            and body["knowledge_scope"] is None, "INVALID_PROJECT_PRIVATE", "Attach method notes to a private CSV with no separate evidence input.")
    if type(wire) is dict and "documents" in wire:
        return notes.collections.parse(wire)
    require(type(wire) is dict and type(wire.get("file_name")) is str and not notes.pdf_capture.is_upload(wire),
            "INVALID_PROJECT_PRIVATE", "The private CSV method input accepts UTF-8 text or Markdown.")
    return notes.parse_attachment(wire)


def authorize(body):
    grant = body["authorization"]
    require(grant["max_actions"] >= 2 and grant["max_evidence_reads"] > 0 and registry.SOURCE in grant["allowed_methods"],
            "METHOD_NOT_AUTHORIZED", "A private methods attachment requires an authorized evidence read after the initial CSV audit.")


def read_evidence(body, receipt):
    """Assemble only the verified and authorized excerpt; the original request retains all input bytes."""
    if receipt.get("status") == "waiting":
        return None
    transport = inputs(body)
    if isinstance(transport, notes.collections.Collection):
        matches = [doc for doc in transport.documents if notes._sha(doc.raw) == receipt["sha256"]]
        require(len(matches) == 1, "EVIDENCE_CHANGED", "The selected method passage must belong to one original document.")
        attachment = matches[0]
    else:
        attachment = transport
    selected = notes.parse_attachment({**attachment.wire(), "locator": receipt["locator"]},
                                      native_lines="automatic_selection" in receipt)
    require(all(receipt[key] == value for key, value in selected.summary().items()),
            "EVIDENCE_CHANGED", "The private methods selection differs from the original CSV study intake.")
    source, selection = selected.evidence()
    return {"sources": [source], "selections": [selection], "remaining_questions": []}


def verify(folder, body, receipt):
    original = notes.verify_saved(folder, receipt)
    if receipt.get("schema_version") == notes.collections.SCHEMA:
        wire = notes.collections.verify(folder, receipt, body["question"])
    else:
        if "automatic_selection" in receipt:
            notes.passages.verify(original, receipt, body["question"])
        locator = None if "automatic_selection" in receipt else receipt["locator"]
        wire = notes.Attachment(receipt["file_name"], original, locator, None).wire()
    require(fingerprint(wire) == fingerprint(body["project_private"]), "EVIDENCE_CHANGED", "Private method notes differ from the original CSV intake.")
    read_evidence(body, receipt)
