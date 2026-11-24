"""Capture an owner-supplied ordinary CSV as a private native research input."""
import base64
import binascii
import hashlib
from pathlib import Path
import re
import unicodedata

from . import numeric_association_adapter as numeric, tabular_quality_adapter as tabular
from .contracts import canonical, fingerprint, ResearchError


ENCODING = "project-private-csv-v1"
MAX_BYTES = 256 * 1024
MISSING = ["", "NA", "N/A", "?", "NaN"]
BOUND_URI = "urn:autoresearch:project-private-csv:"
PREDICT = re.compile(r"\bpredict(?:ing)?\b|\b(?:cross[- ]validat\w*|train|fit)\b|预测|交叉验证|拟合|训练", re.I)
_TARGET = re.compile(r"(?:\bpredict(?:ing)?\s+|\btarget\s*[=:]\s*|预测|目标列\s*[为是=:：]\s*)", re.I)
_INPUTS = re.compile(
    r"(?:\busing\s+|\bfrom\s+)(?:only\s+)?(?P<en>[^.;!?；。！？]+?)"
    r"(?=\s+(?:to predict|on |with |and (?:check|test|compare))|,\s*(?:cross|group|hold)|[.;!?；。！？]|$)"
    r"|(?:使用|用)(?P<zh>[^，；。！？,;]+?)预测", re.I)
_GROUPS = re.compile(r"(?:\bgroup(?:ed)?\s+by\s+|\bsplit by\s+|\bhold out\s+)(?P<en>[^.?!,;]+)"
                     r"|按(?P<zh>[^，。！？；,;.]+?)(?:分组|划分|留组)", re.I)


def _key(name):
    return re.sub(r"[\s_-]+", " ", unicodedata.normalize("NFKC", name).strip(" `'\"")).casefold()


def _list(clause, header):
    names = {name for name in re.split(r"\s*(?:,|、|\band\b|&|和|与)\s*", clause, flags=re.I) if name.strip()}
    keys = {_key(name) for name in names}
    matched = [column for column in header if _key(column) in keys]
    return matched if len(matched) == len(keys) and {_key(column) for column in matched} == keys else []


def pearson_pair(question, header):
    """Return exactly the two named columns in a request for an overall Pearson coefficient."""
    en = re.fullmatch(r"(?:on this table[, ]+)?(?:what is|calculate|compute|report) (?:the )?pearson(?:'s)? "
                      r"(?:r|correlation(?: coefficient)?) (?:between|for) (.+?) and (.+?)"
                      r"(?: in (?:this|the) table)?[?.]?", question.strip(), re.I)
    zh = re.fullmatch(r"(?:在?(?:这份|此|本)表(?:中|里)?[，,]?)?(?:请(?:计算|报告))?(.+?)(?:与|和)(.+?)的"
                      r"(?:皮尔逊|pearson)\s*(?:相关系数|r)(?:是多少|为多少)?[？?。]?", question.strip(), re.I)
    match = en or zh
    if match is None:
        return None
    pairs = [[col for col in header if _key(col) == _key(name)] for name in match.groups()]
    if any(len(names) != 1 for names in pairs) or pairs[0] == pairs[1]:
        return None
    return [pairs[0][0], pairs[1][0]]


def _roles(question, header):
    targets = set()
    for match in _TARGET.finditer(question):
        tail = _key(question[match.end():])
        matches = [name for name in header if tail.startswith(_key(name))
                   and (len(tail) == len(_key(name)) or not tail[len(_key(name))].isalnum())]
        if matches:
            targets.add(max(matches, key=lambda name: len(_key(name))))
    inputs = _INPUTS.search(question)
    groups = _GROUPS.search(question)
    features = _list(inputs["en"] or inputs["zh"], header) if inputs else []
    split = _list(groups["en"] or groups["zh"], header) if groups else []
    target = next(iter(targets)) if len(targets) == 1 else None
    gaps = []
    if PREDICT.search(question):
        if target is None:
            gaps.append("Name the numeric target using its exact CSV column, for example 'predict mpg'.")
        if not features:
            gaps.append("Name the predictor columns, for example 'using weight and displacement to predict mpg'.")
        if groups and not split:
            gaps.append("Identify the exact CSV column(s) that define the requested held-out groups.")
        if target in features or target in split or set(features).intersection(split):
            gaps.append("Use distinct predictor, target and split-group columns.")
    return {"target": target, "features": features, "groups": split}, gaps


def capture(entry, question, owner_digest):
    if type(entry) is not dict or set(entry) != {"encoding", "sha256", "bytes_base64", "file_name"} or entry["encoding"] != ENCODING:
        raise ResearchError("INVALID_PRIVATE_CSV", "Supply one original private CSV, its file name and SHA-256.")
    name = tabular._filename(entry["file_name"])
    if Path(name).suffix.lower() != ".csv" or type(entry["bytes_base64"]) is not str or len(entry["bytes_base64"]) > 4 * ((MAX_BYTES + 2) // 3):
        raise ResearchError("INVALID_PRIVATE_CSV", "Supply a UTF-8 .csv file up to 256 KiB.")
    try:
        raw = base64.b64decode(entry["bytes_base64"], validate=True)
    except (ValueError, binascii.Error):
        raise ResearchError("INVALID_PRIVATE_CSV", "The original CSV transport is invalid.") from None
    digest = hashlib.sha256(raw).hexdigest()
    if not 0 < len(raw) <= MAX_BYTES or entry["sha256"] != digest:
        raise ResearchError("EVIDENCE_CHANGED", "The private CSV bytes differ from their declared size or digest.")
    if not isinstance(question, str) or not 1 <= len(question) <= 512:
        raise ResearchError("INVALID_REQUEST", "Provide a bounded research question.")
    header, rows, _ = tabular._records(raw, {"delimiter": ",", "numeric_columns": [], "key_columns": [], "group_columns": []})
    roles, gaps = _roles(question, header)
    pair = pearson_pair(question, header)
    if pair:
        roles = {"target": pair[1], "features": pair[:1], "groups": []}
    missing = set(MISSING)
    observed_numeric = [column for index, column in enumerate(header)
                        if any(numeric._finite(row[index], missing) is not None for row, _ in rows)]
    declared = [name for name in [*roles["features"], roles["target"]] if name]
    if any(name not in observed_numeric for name in declared):
        gaps.append("The named target and features must each contain finite numeric measurements.")
    columns = list(dict.fromkeys(declared)) if declared and not gaps else observed_numeric
    if not columns or len(columns) > 32:
        raise ResearchError("UNSUPPORTED_SCOPE", "The private numeric audit needs 1..32 named numeric columns with observed values.")
    target = roles["target"] if roles["target"] in columns and not gaps else None
    spec = {"schema_version": "tabular-quality-spec-v1", "file": name, "dataset_label": "Project-private CSV",
            "source_url": BOUND_URI + owner_digest, "license_note": "Project owner supplied original for local use only.",
            "sample_unit": "one CSV record", "group_columns": roles["groups"], "key_columns": [], "numeric_columns": columns,
            "target_column": target, "target_unit": "unspecified source units" if target else None,
            "delimiter": ",", "missing_tokens": MISSING,
            "provenance": {"origin_sha256": digest, "description": "Original uploaded bytes. Column roles originate in the project's question."}}
    spec_raw = canonical(spec).encode()
    packet = {"schema_version": "tabular-quality-source-v1", "spec_source": tabular._asset("spec.json", spec_raw),
              "source": tabular._asset(name, raw), "spec": spec, "scope": tabular._scope(spec, digest)}
    packet["snapshot_sha256"] = fingerprint(packet)
    tabular._checked(packet)
    return canonical(packet).encode(), {**({"pearson_pair": pair} if pair else {}), "sha256": digest, "file_name": name, "bytes": len(raw), "header": header,
                                      "roles": roles, "missing_evidence": gaps}
