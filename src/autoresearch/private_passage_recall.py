"""Rank candidates with project-only native OKS and bind each hit to the supplied original."""
from hashlib import sha256
import re

from . import oks_source_entry as oks
from .research_project import require
from .research_recipe import parse_json


MAX_PASSAGES = 64
PATH = re.compile(r"raw/passage-([1-9]\d{0,4})-([1-9]\d{0,4})\.md\Z")
DOCUMENT_PATH = re.compile(r"raw/doc-([a-f0-9]{64})-passage-([1-9]\d{0,4})-([1-9]\d{0,4})\.md\Z")
_PAGE_PATH = re.compile(r"raw/page-[1-9]\d{0,2}\.md\Z")
_WORD = re.compile(r"[a-z][a-z_0-9-]*|\d+(?:\.\d+)?|[\u3400-\u9fff]+")
_STOP = set(("what which is are does do did that this the and or but using use of for in from to by a an as on at "
             "with under how verify check compare original source private read note attached document protocol file "
             "marked title volume xml").split())
_PROTOCOL_QUERY = "zero rate threshold share recorded group zeros 零值比例 阈值 分组"
_TOPIC_LEGACY_BASIS = "uci_energy_sample_association_v1"
_TOPIC_BASIS = "uci_energy_sample_association_v2"
_TOPIC_METHOD = r"(?:\bPearson(?:['’]s)?\b|\blinear (?:association|correlation|relationship)\b|线性(?:关联|相关|关系)|皮尔逊)"
_TOPIC_NEGATION = re.compile(r"\b(?:not|never|neither|no|don['’]t|reject(?:s|ed|ing)?|avoid(?:s|ed|ing)?)\b"
                             r"|(?:不要|不得|不应|不算|不采用|不使用|不计算|不推荐|拒绝|并无)", re.I)
_TOPIC_ADDITIONAL_NEGATION = re.compile(r"\b(?:against|unsuitable|inappropriate)\b|不建议|不宜|不适用", re.I)
_TOPIC_JOIN = r"\s*(?:\b(?:and|with|versus|vs)\b|和|与|及|、)\s*"
_METHOD_FOR_PAIR = (r"(?:(?:\s+(?:correlation(?:\s+coefficient)?|r))?\s+(?:between|of|for|on|to\s+(?:describe|quantify|measure))"
                    r"\s+(?:the\s+)?(?:same\s+)?(?:sample\s+)?"
                    r"|(?:相关(?:系数)?|系数)?\s*(?:用于|描述|衡量|计算|核对)\s*)")
_PAIR_FOR_METHOD = (r"(?:的(?:样本)?\s*|\s*[,，]?\s*(?:用|采用|计算|报告|使用)\s*"
                    r"|\s*[,，:：]?\s+(?:with|using|use|report|estimate|compute|calculate)\s+(?:the\s+)?(?:sample\s+)?)")
_TOPIC_PAIR_END = (r"(?:\s+(?:relationship|association|correlation)\b|的(?:样本)?(?:线性)?(?:关联|相关(?:性)?|关系))?"
                   r"(?=\s*(?:$|[,，:：)]|\s+(?:on|across|using|within|in)\b))")
_SETEXT = re.compile(r"\s*(?:=+|-+)\s*\Z")
_METHOD_OBJECT = re.compile(_METHOD_FOR_PAIR, re.I)


def _sha(raw):
    return sha256(raw).hexdigest()


def _terms(text):
    result = set()
    for word in _WORD.findall(text.casefold()):
        if "\u3400" <= word[0] <= "\u9fff":
            result.update(word[i:i + 2] for i in range(len(word) - 1))
        elif word not in _STOP and (len(word) >= 3 or "." in word):
            result.add(word)
    return result


def passages(raw):
    # The evidence adapter decodes UTF-8-SIG and counts only CR, LF and CRLF as line breaks.
    offset = 3 if raw.startswith(b"\xef\xbb\xbf") else 0
    lines = re.findall(r"[^\r\n]*(?:\r\n|\r|\n|$)", raw[offset:].decode("utf-8"))
    result = {}
    first = None
    first_byte = offset
    for number, line in enumerate(lines, 1):
        gap = not line.strip()
        if first is not None and (gap or line.lstrip().startswith("#") or number - first >= 256):
            last = number - 1
            locator = {"kind": "text_lines", "value": str(first) if last == first else f"{first}-{last}"}
            result[f"raw/passage-{first}-{last}.md"] = (raw[first_byte:offset], {
                "locator": locator, "start_byte": first_byte, "end_byte": offset})
            first = None
        if first is None and not gap:
            first, first_byte = number, offset
        offset += len(line.encode())
    require(0 < len(result) <= MAX_PASSAGES, "PROJECT_PRIVATE_PASSAGES_UNSUPPORTED",
            "Automatic search supports 1..64 paragraphs or sections. Supply exact lines for longer documents.")
    return result


def _query(question, topic_fields=None, topic_basis=_TOPIC_BASIS):
    if topic_fields:
        query = " ".join([question, *(name for field in topic_fields for name in field), "Pearson linear association 线性关联 相关系数 皮尔逊"])
        return query, topic_basis
    from . import workbench_source_protocol as protocol
    _, rule = protocol.request(question, None)
    return (_PROTOCOL_QUERY, "requested_zero_rate_protocol") if rule else (question, "original_question")


def _field_pattern(names):
    aliases = [r"\b" + re.escape(name).replace(r"\ ", r"[ -]+") + r"\b" if name.isascii() else re.escape(name) for name in names]
    return "(?:" + "|".join(aliases) + ")"


def _topic_matches(text, fields, basis=_TOPIC_BASIS):
    first, second = map(_field_pattern, fields)
    pair = f"(?:{first}{_TOPIC_JOIN}{second}|{second}{_TOPIC_JOIN}{first})"
    strict = basis == _TOPIC_BASIS
    pair_end = _TOPIC_PAIR_END if strict else ""
    method_first = re.compile(f"{_TOPIC_METHOD}{_METHOD_FOR_PAIR}{pair}{pair_end}", re.I)
    pair_first = re.compile(f"{pair}{_PAIR_FOR_METHOD}{_TOPIC_METHOD}", re.I)
    lines = text.splitlines()
    body = " ".join(line.strip() for index, line in enumerate(lines) if not line.lstrip().startswith("#")
                    and not (index + 1 < len(lines) and _SETEXT.fullmatch(lines[index + 1])))
    clauses = [clause for clause in re.split(r"[.!?;。！？；]", body) if method_first.search(clause)
               or any(not _METHOD_OBJECT.match(clause, match.end()) for match in pair_first.finditer(clause))]
    return bool(clauses) and all(not _TOPIC_NEGATION.search(clause)
                                and not (strict and _TOPIC_ADDITIONAL_NEGATION.search(clause)) for clause in clauses)


def _fit(content, query, query_terms, topic_fields=None, topic_basis=_TOPIC_BASIS):
    text = content.decode()
    if topic_fields:
        return len(_terms(text) & query_terms), _topic_matches(text, topic_fields, topic_basis)
    # An explicit regulation coordinate is part of the requested identity.
    sections = re.findall(r"(?:§+|\bsection\s+)\s*(\d+\.\d+)", query.casefold())
    terms = _terms(text)
    return len(terms & query_terms), all(section in terms for section in sections)


def _decision(rows, candidates, query, terms, topic_fields=None, topic_basis=_TOPIC_BASIS):
    if topic_fields:
        # A second eligible original is ambiguous even if OKS omits it or ranks it lower.
        qualified = ["oks://" + path for path, (content, _) in candidates.items()
                     if _topic_matches(content.decode(), topic_fields, topic_basis)]
        if len(qualified) > 1:
            return None, "PROJECT_PRIVATE_AMBIGUOUS"
        chosen = next((row for row in rows if row["uri"] in qualified), None)
        return (chosen, "PROJECT_PRIVATE_PASSAGE_SELECTED") if chosen else (None, "PROJECT_PRIVATE_NO_MATCH")
    minimum = max(2, min(3, len(terms)))
    qualified = [row for row in rows if row["scope_match"] and row["matching_terms"] >= minimum]
    if not qualified:
        return None, "PROJECT_PRIVATE_NO_MATCH"
    best = qualified[0]
    if any(row["matching_terms"] >= best["matching_terms"] or
           (row["relevance"] >= best["relevance"] * .9 and row["matching_terms"] >= best["matching_terms"] - 1)
           for row in qualified[1:]):
        return None, "PROJECT_PRIVATE_AMBIGUOUS"
    # Recall returns at most four hits. A strong omitted candidate prevents a claim of unique identification.
    seen = {row["uri"] for row in rows}
    for path, (content, _) in candidates.items():
        if "oks://" + path not in seen:
            count, matches = _fit(content, query, terms)
            if matches and count >= best["matching_terms"]:
                return None, "PROJECT_PRIVATE_AMBIGUOUS"
    return best, "PROJECT_PRIVATE_PASSAGE_SELECTED"


def rank_candidates(catalog, root, candidates, source_sha256, question, *, topic_fields=None):
    """Candidates map local OKS paths to (exact UTF-8 bytes, original locator and offsets)."""
    (root / "raw").mkdir()
    for path, (content, _) in candidates.items():
        require(PATH.fullmatch(path) or DOCUMENT_PATH.fullmatch(path) or _PAGE_PATH.fullmatch(path), "EVIDENCE_CHANGED", "Invalid private candidate path.")
        (root / path).write_bytes(content)
    query, basis = _query(question, topic_fields)
    args = [str(catalog.executable), "recall", "--search-backend", "native", "--goal", "none",
            "--limit", str(oks.RECALL_LIMIT), "--format", "json", "--", query]
    reply = parse_json(oks._bounded_command(args, root, byte_limit=oks.MAX_RECALL_BYTES),
                       maximum=oks.MAX_RECALL_BYTES, code="PROJECT_PRIVATE_RECALL_FAILED")
    rows = reply.get("episodic")
    require(reply.get("schema_version") == "recall-response/v1" and reply.get("query") == query and reply.get("knowledge") == []
            and reply.get("goal", {}).get("mode") == "none" and reply.get("limit") == oks.RECALL_LIMIT
            and type(rows) is list and len(rows) <= oks.RECALL_LIMIT, "PROJECT_PRIVATE_RECALL_FAILED", "Unexpected private OKS response.")
    proof = {"source_sha256": source_sha256, "query_sha256": _sha(query.encode()), "candidate_count": len(candidates),
             "query_basis": basis, "hits": []}
    terms = _terms(query)
    seen = set()
    for rank, hit in enumerate(rows, 1):
        path = hit.get("source_path") if isinstance(hit, dict) else None
        require(type(path) is str and path in candidates and path not in seen and oks._hit("episodic", hit, path)
                and hit["rank"] == rank and hit.get("type") == "raw" and type(hit.get("snippet")) is str and hit["snippet"]
                and type(hit.get("relevance")) in (int, float) and 0 <= hit["relevance"] <= 1,
                "PROJECT_PRIVATE_RECALL_FAILED", "Native hit cannot be tied to one private candidate.")
        seen.add(path)
        content, binding = candidates[path]
        text = content.decode().replace("\r\n", "\n").replace("\r", "\n")
        require(hit["snippet"] in text.lower(), "EVIDENCE_CHANGED", "The native passage snippet differs from the original bytes.")
        count, matches = _fit(content, query, terms, topic_fields, basis)
        proof["hits"].append({**binding, "uri": hit["uri"], "rank": rank, "relevance": hit["relevance"],
                              "matching_terms": count, "scope_match": matches, "selection_sha256": _sha(content)})
    chosen, code = _decision(proof["hits"], candidates, query, terms, topic_fields, basis)
    proof["code"] = code
    if chosen:
        proof.update({key: chosen[key] for key in ("rank", "uri", "start_byte", "end_byte") if key in chosen})
    return chosen, proof


def verify(raw, receipt, question, *, topic_fields=None):
    require(len(raw) == receipt["bytes"], "EVIDENCE_CHANGED", "The private original length changed.")
    verify_candidates(passages(raw), _sha(raw), receipt, question, topic_fields=topic_fields)


def verify_candidates(candidates, source_sha256, receipt, question, *, topic_fields=None):
    auto = receipt["automatic_selection"]
    # A pre-existing receipt keeps its own search policy on replay.
    saved_basis = auto.get("query_basis")
    if saved_basis not in (_TOPIC_LEGACY_BASIS, _TOPIC_BASIS):
        topic_fields = None
    query, basis = _query(question, topic_fields, saved_basis)
    terms = _terms(query)
    rows = auto.get("hits")
    require(auto.get("source_sha256") == source_sha256 == receipt["sha256"] and auto.get("candidate_count") == len(candidates) and auto.get("query_basis") == basis
            and auto.get("query_sha256") == _sha(query.encode()) and type(rows) is list and len(rows) <= oks.RECALL_LIMIT,
            "EVIDENCE_CHANGED", "The private passage search no longer matches its frozen question and original.")
    seen = set()
    for rank, row in enumerate(rows, 1):
        uri = row.get("uri") if type(row) is dict else None
        path = uri.removeprefix("oks://") if type(uri) is str else ""
        require(path in candidates and path not in seen and uri == "oks://" + path and type(row.get("rank")) is int
                and row["rank"] == rank and type(row.get("relevance")) in (int, float) and 0 <= row["relevance"] <= 1,
                "EVIDENCE_CHANGED", "Invalid saved private passage rank.")
        seen.add(path)
        content, binding = candidates[path]
        count, matches = _fit(content, query, terms, topic_fields, basis)
        require(row == {**binding, "uri": uri, "rank": rank, "relevance": row["relevance"],
                        "matching_terms": count, "scope_match": matches, "selection_sha256": _sha(content)},
                "EVIDENCE_CHANGED", "The saved search hit does not match the original byte range.")
    chosen, code = _decision(rows, candidates, query, terms, topic_fields, basis)
    require(auto["code"] == code and (chosen is None or (
                all(auto.get(key) == chosen[key] for key in ("rank", "uri", "start_byte", "end_byte") if key in chosen)
                and all(receipt[key] == chosen[key] for key in ("uri", "locator", "selection_sha256")))),
            "EVIDENCE_CHANGED", "The saved private selection differs from the ranked passages.")
