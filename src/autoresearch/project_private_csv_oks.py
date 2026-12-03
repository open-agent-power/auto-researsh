"""Project-local OKS schema evidence for a sealed private CSV original."""

from base64 import b64decode
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import method_registry as registry, oks_source_entry as oks, project_private_oks as privacy, tabular_quality_adapter as tabular
from . import private_csv_screening as screening, workbench_prediction_experiment as prediction, workbench_private_csv as private_csv
from .contracts import ResearchError, canonical, fingerprint
from .research_project import require, safe_path, write_bytes_once
from .research_recipe import parse_json
from .source_evidence_adapter import _read_file


FOLDER = "private-csv-oks"
RAW = "raw/native-csv-header.md"
RECIPE_ID = "tabular-quality-audit"
PEARSON_RECIPE = "tabular-numeric-association"
GROUP_RECIPE = "tabular-group-first"
ADAPTIVE_POLICY = "tabular-observed-coverage-v1"
CARD = f"wiki/tabular/strategies/{RECIPE_ID}.md"
RIDGE_DESIGN = "workbench-ridge-validation-v1"


def _card_path(recipe_id):
    require(recipe_id in (RECIPE_ID, RIDGE_DESIGN, PEARSON_RECIPE, GROUP_RECIPE, screening.RECIPE), "EVIDENCE_CHANGED", "No private CSV recipe card matches this design.")
    return f"wiki/tabular/strategies/{recipe_id}.md"

_SHA = re.compile(r"[a-f0-9]{64}\Z")
_METADATA_LIMIT = 32 * 1024
_MAX_CSV_BYTES = 256 * 1024
_SCOPE = "project_private"
_SOURCE = "project-private-csv-v1"
_RECEIPT = "project-private-csv-oks-v1"
_CANDIDATE_RECEIPT = "project-private-csv-oks-v2"
_ADAPTIVE_RECEIPT = "project-private-csv-oks-v3"
_SCREENING_RECEIPT = "project-private-csv-oks-v4"
_REVIEWED = (RECIPE_ID, PEARSON_RECIPE, RIDGE_DESIGN)
_ADAPTIVE = (RECIPE_ID, GROUP_RECIPE, PEARSON_RECIPE)
_SCREENING = (RECIPE_ID, screening.RECIPE)
_ASSOCIATION = re.compile(r"\b(?:pearson|correlat\w*|associations?)\b|皮尔逊|相关|关联", re.I)
_CARD_SCOPE = {
    screening.RECIPE: "Screen one named target for its strongest sample linear association across the numeric CSV columns. "
                      "Make incomparable rows, invalid cells and possible encoding visible. "
                      "哪一数值列和目标列的样本线性关联最强。工具 data.tabular-quality-audit 和 data.numeric-association。",
    RECIPE_ID: "Profile observed numeric columns, count zero, missing and invalid values, and preserve the denominator. "
               "数据质量审计，统计数值列、零值与缺失。 Tool: data.tabular-quality-audit.",
    PEARSON_RECIPE: "Measure overall sample Pearson r between exactly two named numeric columns after the audit. "
                    "皮尔逊相关系数，两列有效数值配对。 Tools: data.tabular-quality-audit, data.numeric-association.",
    GROUP_RECIPE: "Locate missing or unusable measured values across the named recorded groups after the audit. "
                  "按原表字段分组查看数值缺失。 Tool: data.grouped-quality-profile.",
    RIDGE_DESIGN: "Use Ridge to predict the named numeric target from distinct declared predictors. Run five-fold "
                  "cross-validation, with a held-out group check when required, after the audit. "
                  "预测数值目标，拟合并交叉验证，可按声明列留组。 CPU only, ten fits per held-out comparison.",
}


def _sha(raw):
    return sha256(raw).hexdigest()


@dataclass(frozen=True)
class Launcher:
    executable: Path
    executable_sha256: str

    @classmethod
    def open(cls, path, executable_sha256):
        require(os.name == "posix" and type(executable_sha256) is str and _SHA.fullmatch(executable_sha256),
                "PROJECT_PRIVATE_OKS_UNAVAILABLE", "Private CSV OKS needs a pinned POSIX host launcher.")
        launcher = cls(Path(path).absolute(), executable_sha256)
        launcher._check_executable()
        with TemporaryDirectory(prefix="autoresearch-private-csv-version-") as folder:
            version = oks._bounded_command([str(launcher.executable), "--version"], Path(folder), byte_limit=128)
            require(version.strip() == oks.OKS_VERSION.encode(), "OKS_VERSION_MISMATCH", "Use the reviewed local OKS version.")
        return launcher

    def _check_executable(self):
        actual = _read_file(safe_path(self.executable), oks.MAX_CARD_BYTES)
        require(_sha(actual) == self.executable_sha256, "OKS_EXECUTABLE_CHANGED", "The approved private OKS launcher changed.")


@dataclass(frozen=True)
class Capture:
    receipt: dict
    files: dict


def _header_reference(profile):
    return {"field_names": profile["header"], "declared_roles": profile["roles"],
            "original_sha256": profile["sha256"], "original_bytes": profile["bytes"],
            "locator": {"kind": "csv_record", "value": "1"}, "role_claims_verified": False}


def _documents(profile, recipe_id):
    require(recipe_id in (RECIPE_ID, RIDGE_DESIGN, PEARSON_RECIPE, GROUP_RECIPE, screening.RECIPE) and type(profile) is dict and type(profile["header"]) is list
            and type(profile["roles"]) is dict and type(profile["bytes"]) is int
            and 1 <= profile["bytes"] <= _MAX_CSV_BYTES and type(profile["sha256"]) is str and _SHA.fullmatch(profile["sha256"]),
            "EVIDENCE_CHANGED", "Bind the approved native CSV profile and its reviewed primary recipe.")
    reference = _header_reference(profile)
    source = ("# Project-private CSV header\n\n" + canonical(reference) + "\n").encode("utf-8")
    require(len(source) <= _METADATA_LIMIT, "PROJECT_PRIVATE_OKS_UNAVAILABLE", "The private CSV header is too large for its bounded view.")
    card = f'''---
title: Project-private CSV tabular quality audit
type: strategy
area: tabular
status: provisional
source_type: auto
created: "2026-11-24"
---
Reviewed native recipe {RECIPE_ID}. Compare the actual local CSV header and the explicit target, feature and group roles before using the first allowed quality tool. Preserve missing roles and use the original project-bound dataset only.
'''.encode("utf-8")
    if recipe_id == RIDGE_DESIGN:
        card = (f'---\ntitle: Project-private CSV Ridge validation\ntype: strategy\narea: tabular\nstatus: provisional\n'
                f'source_type: auto\ncreated: "2026-11-24"\n---\nReviewed native recipe {RIDGE_DESIGN}. '
                'Use the owner-declared features and target, compute random-split Ridge validation, conditionally hold out '
                'declared groups, and test saved predictions under the original cumulative allowance.\n').encode()
    if recipe_id == PEARSON_RECIPE:
        card = (f'---\ntitle: Project-private CSV Pearson correlation\ntype: strategy\narea: tabular\nstatus: provisional\n'
                f'source_type: auto\ncreated: "2026-11-24"\n---\nReviewed native recipe {PEARSON_RECIPE}. '
                'Audit the two named columns. Compute the overall Pearson correlation for complete pairs, '
                'reporting the denominator, missing pairs and reasons for an undefined result.\n').encode()
    if recipe_id == GROUP_RECIPE:
        card = (f'---\ntitle: Project-private CSV grouped missing values\ntype: strategy\narea: tabular\nstatus: provisional\n'
                f'source_type: auto\ncreated: "2026-11-24"\n---\nReviewed native recipe {GROUP_RECIPE}. '
                'Count and locate observed missing or unusable values by the declared original grouping column. '
                'Retain the row denominator and distinguish recorded group concentration from causation.\n').encode()
    if recipe_id == screening.RECIPE:
        card = (f'---\ntitle: Project-private CSV strongest sample association\ntype: strategy\narea: tabular\nstatus: provisional\n'
                f'source_type: auto\ncreated: "2026-11-24"\n---\nReviewed native recipe {screening.RECIPE}. '
                'Audit the original numeric columns. Screen all candidates with complete-pair Pearson correlation, '
                'reporting row coverage and ties without assumptions about causes or populations.\n').encode()
    return {RAW: source, _card_path(recipe_id): card}


def unavailable():
    return {"schema_version": _RECEIPT, "scope": _SCOPE, "status": "unavailable", "lookup_count": 0,
            "code": "PROJECT_PRIVATE_OKS_DISABLED"}


def _hit(recall, channel, path, identity):
    rows = recall.get(channel)
    require(type(rows) is list and len(rows) <= oks.RECALL_LIMIT and all(type(item) is dict for item in rows),
            "PROJECT_PRIVATE_OKS_UNAVAILABLE", "Unexpected native private CSV OKS result.")
    hits = [item for item in rows if oks._hit(channel, item, path) and identity(item)]
    require(len(hits) == 1, "PROJECT_PRIVATE_OKS_NO_MATCH", "The registered private CSV header or its matching recipe was not recalled.")
    return {key: hits[0][key] for key in ("uri", "rank")}


def _reviewed_documents(profile, deck=_REVIEWED):
    files = {}
    for recipe_id in deck:
        files.update(_documents(profile, recipe_id))
        files[_card_path(recipe_id)] += ("\n" + _CARD_SCOPE[recipe_id] + "\n").encode()
    return files


def is_candidate_receipt(receipt):
    return isinstance(receipt, dict) and receipt.get("schema_version") in (_CANDIDATE_RECEIPT, _ADAPTIVE_RECEIPT, _SCREENING_RECEIPT)


def is_adaptive_receipt(receipt):
    return isinstance(receipt, dict) and receipt.get("schema_version") == _ADAPTIVE_RECEIPT


def is_screening_receipt(receipt):
    return isinstance(receipt, dict) and receipt.get("schema_version") == _SCREENING_RECEIPT


def _receipt_deck(receipt):
    if is_screening_receipt(receipt):
        return _SCREENING
    return _ADAPTIVE if is_adaptive_receipt(receipt) else _REVIEWED


def _query(question, *, adaptive=False, screen=False):
    if screen:
        return f"Project-private CSV header numeric quality audit and strongest sample Pearson screening. {question}"
    focus = " Data quality audit, grouped missing values and pairwise association." if adaptive else ""
    return f"Project-private CSV header reviewed tabular research.{focus} {question}"


def _requested(question, profile):
    if profile.get("pearson_screening"):
        return screening.RECIPE
    if private_csv.private_zero_objective.terms(question):
        return RECIPE_ID
    if profile.get("pearson_pair"):
        return PEARSON_RECIPE
    if private_csv.PREDICT.search(question):
        return RIDGE_DESIGN
    if _ASSOCIATION.search(question):
        return PEARSON_RECIPE
    return RECIPE_ID


def _requested_blockers(requested, question, profile, grant, ridge_design, *, audit_completed):
    if requested == RECIPE_ID:
        return []
    blockers = list(profile["missing_evidence"])
    tools = set(grant["effective_methods"])
    min_actions = 1 if audit_completed else 2
    if grant["max_tool_calls"] < min_actions or grant["max_actions"] < min_actions:
        blockers.append(f"Allow at least {min_actions} local tools and actions for this stage.")
    if requested in (PEARSON_RECIPE, screening.RECIPE):
        if requested == PEARSON_RECIPE and not profile.get("pearson_pair"):
            blockers.append("Specify the two exact numeric columns for a single overall Pearson correlation.")
        if registry.NUMERIC not in tools:
            blockers.append("The authorization needs the local numeric association tool.")
    if requested == RIDGE_DESIGN:
        if prediction.METHODS["random_cv"] not in tools or grant.get("max_fit_attempts", 0) < 10:
            blockers.append("The authorization needs local random Ridge validation and at least ten fit attempts for one comparison.")
        group_required = prediction._requested_group(question) is not None or bool(private_csv._GROUPS.search(question))
        if group_required and (prediction.METHODS["group_cv"] not in tools or grant.get("max_fit_attempts", 0) < 20
                               or grant["max_tool_calls"] <= min_actions or grant["max_actions"] <= min_actions):
            blockers.append("The requested held-out group comparison needs its local tool, twenty fit attempts, and room for both comparisons.")
        if not ridge_design and not blockers:
            blockers.append("Provide the original numeric target and predictor roles for the reviewed five-fold Ridge design.")
    return list(dict.fromkeys(blockers))


def _choose(hits, source, requested, blockers, *, audit_allowed=True):
    candidates = []
    for hit in sorted(hits, key=lambda match: match["rank"]):
        recipe_id = hit["id"]
        if source is None:
            verdict, reason = "ineligible", "The sealed original's header had no verified hit."
        elif recipe_id == requested and not blockers:
            verdict, reason = "applicable", "The question, original column roles and allowance match this reviewed card."
        elif recipe_id == requested:
            verdict, reason = "ineligible", "The requested recipe requires the conditions listed in missing_evidence."
        elif recipe_id == RECIPE_ID:
            verdict, reason = (("audit_only", "This card can describe the table while the requested analysis waits.") if audit_allowed
                               else ("ineligible", "The original grant does not authorize the local quality audit."))
        else:
            verdict, reason = "ineligible", "This card answers a different question."
        candidates.append({**hit, "verdict": verdict, "reason": reason})
    chosen = next((hit for hit in candidates if hit["verdict"] == "applicable"), None)
    if chosen is None:
        chosen = next((hit for hit in candidates if hit["verdict"] == "audit_only"), None)
    missing = list(blockers)
    if source is None:
        missing.append("Restore local OKS recall of the header bound to the original CSV digest.")
    if not any(hit["id"] == requested for hit in candidates):
        missing.append(f"Restore local OKS recall of the reviewed {requested} recipe card.")
    selected = chosen["id"] if chosen else None
    reason = (chosen["reason"] if chosen else "No verified and applicable local recipe is available.")
    selector = {"requested": requested, "selected": selected, "reason": reason, "missing_evidence": missing}
    keys = ("uri", "rank", "id", "card_sha256")
    return candidates, {key: chosen[key] for key in keys} if chosen else None, selector


def _choose_screening(hits, source, profile, grant):
    audit_eligible = (RECIPE_ID in {item["id"] for item in hits}
                      and "data.tabular-quality-audit" in grant["effective_methods"])
    blockers = _requested_blockers(screening.RECIPE, "", profile, grant, False, audit_completed=False)
    if not audit_eligible:
        blockers.append("Restore the reviewed audit card and authorize the quality audit before screening.")
    return _choose(hits, source, screening.RECIPE, blockers, audit_allowed=audit_eligible)


def _choose_adaptive(hits, source, profile, grant):
    methods = {RECIPE_ID: "data.tabular-quality-audit", GROUP_RECIPE: "data.grouped-quality-profile", PEARSON_RECIPE: registry.NUMERIC}
    candidates = []
    for hit in sorted(hits, key=lambda entry: entry["rank"]):
        recipe = hit["id"]
        if source is None:
            reason = "The sealed original's header had no verified hit."
        elif methods[recipe] not in grant["effective_methods"]:
            reason = "The original grant does not include this card's method."
        elif recipe != RECIPE_ID and profile["missing_evidence"]:
            reason = "The original numeric roles need clarification before a follow-up."
        else:
            reason = None
        candidates.append({**hit, "verdict": "ineligible" if reason else "applicable",
                           "reason": reason or "The card is eligible to be compared after the first audit."})
    audit = next((entry for entry in candidates if entry["id"] == RECIPE_ID and entry["verdict"] == "applicable"), None)
    missing = [] if audit else ["Restore local recall of the original CSV header and the reviewed quality audit card."]
    selector = {"requested": ADAPTIVE_POLICY, "selected": RECIPE_ID if audit else None, "missing_evidence": missing,
                "reason": "Compare only recalled authorized follow-ups after the audit." if audit else "No verified first audit is available."}
    keys = ("uri", "rank", "id", "card_sha256")
    return candidates, {key: audit[key] for key in keys} if audit else None, selector


def _source_ref(rank, profile, files):
    return {"uri": "oks://" + RAW, "rank": rank, "sha256": profile["sha256"], "header_view_sha256": _sha(files[RAW]),
            "locator": _header_reference(profile)["locator"]}


def _card_ref(recipe_id, rank, files):
    name = _card_path(recipe_id)
    return {"uri": "oks://" + name, "rank": rank, "id": recipe_id, "card_sha256": _sha(files[name])}


def _verified_unique(rows, channel, path, match):
    hits = [row for row in rows if oks._hit(channel, row, path) and match(row)]
    require(len(hits) <= 1, "PROJECT_PRIVATE_OKS_UNAVAILABLE", "Duplicate identity in private CSV OKS recall.")
    return hits[0]["rank"] if hits else None


def prepare_candidates(launcher, profile, question, grant, ridge_design, *, audit_completed=False):
    """Consult one native local index; only a verified applicable hit can authorize a recipe."""
    adaptive = bool(profile.get("adaptive_association"))
    screen = bool(profile.get("pearson_screening"))
    if launcher is None:
        require(not adaptive and not screen, "PROJECT_PRIVATE_OKS_DISABLED", "This private follow-up needs its original local OKS launcher.")
        return Capture(unavailable(), {})
    launcher._check_executable()
    deck = _SCREENING if screen else _ADAPTIVE if adaptive else _REVIEWED
    files = _reviewed_documents(profile, deck)
    query = _query(question, adaptive=adaptive, screen=screen)
    response = _recall(launcher, files, query)
    raw_rank = _verified_unique(response["episodic"], "episodic", RAW,
               lambda item: item.get("type") == "raw" and item.get("source_path") == RAW and type(item.get("snippet")) is str
               and bool(item["snippet"]) and item["snippet"] in files[RAW].decode().lower())
    hits = []
    for recipe_id in deck:
        path = _card_path(recipe_id)
        rank = _verified_unique(response["knowledge"], "knowledge", path,
                lambda item: item.get("type") == "strategy" and item.get("slug") == recipe_id
                and type(item.get("body_preview")) is str and recipe_id in item["body_preview"]
                and item["body_preview"].strip() in files[path].decode())
        if rank is not None:
            hits.append(_card_ref(recipe_id, rank, files))
    require(len({hit["rank"] for hit in hits}) == len(hits), "PROJECT_PRIVATE_OKS_UNAVAILABLE", "Duplicate ranks in private CSV OKS recall.")
    source = _source_ref(raw_rank, profile, files) if raw_rank else None
    if adaptive:
        candidates, recipe, selection = _choose_adaptive(hits, source, profile, grant)
    elif screen:
        candidates, recipe, selection = _choose_screening(hits, source, profile, grant)
    else:
        requested = _requested(question, profile)
        blockers = _requested_blockers(requested, question, profile, grant, ridge_design, audit_completed=audit_completed)
        candidates, recipe, selection = _choose(hits, source, requested, blockers)
    receipt = {"schema_version": _SCREENING_RECEIPT if screen else _ADAPTIVE_RECEIPT if adaptive else _CANDIDATE_RECEIPT,
               "scope": _SCOPE, "status": "recalled" if recipe else "no_applicable_recipe",
               "oks_version": oks.OKS_VERSION, "lookup_count": 1, "source": source, "original_sha256": profile["sha256"],
               "candidates": candidates, "query_sha256": _sha(query.encode()), "authorization_sha256": fingerprint(grant), "recipe": recipe,
               "conditions": {"ridge_design": bool(ridge_design), "audit_completed": audit_completed}, "selection": selection}
    return Capture({**receipt, "receipt_sha256": fingerprint(receipt)}, files)


def _recall(launcher, files, query):
    with TemporaryDirectory(prefix="autoresearch-private-csv-oks-") as directory:
        root = Path(directory)
        for name, data in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        command = [str(launcher.executable), "recall", "--search-backend", "native", "--goal", "none",
                   "--limit", str(oks.RECALL_LIMIT), "--format", "json", "--", query]
        response = parse_json(oks._bounded_command(command, root, byte_limit=oks.MAX_RECALL_BYTES), maximum=oks.MAX_RECALL_BYTES,
                              code="PROJECT_PRIVATE_OKS_UNAVAILABLE")
        require(response.get("schema_version") == "recall-response/v1" and response.get("query") == query
                and response.get("limit") == oks.RECALL_LIMIT and type(response.get("goal")) is dict
                and response["goal"].get("mode") == "none", "PROJECT_PRIVATE_OKS_UNAVAILABLE", "Unexpected private CSV OKS response.")
        for channel in ("episodic", "knowledge"):
            rows = response.get(channel)
            require(type(rows) is list and len(rows) <= oks.RECALL_LIMIT and all(type(row) is dict for row in rows),
                    "PROJECT_PRIVATE_OKS_UNAVAILABLE", "Unexpected native private CSV OKS result.")
        return response


def prepare(launcher, profile, question, recipe_id):
    """Reproduce the historical single-card recipe receipt."""
    if launcher is None:
        return Capture(unavailable(), {})
    launcher._check_executable()
    files = _documents(profile, recipe_id)
    response = _recall(launcher, files, f"Project-private CSV header {recipe_id} {question}")
    raw = _hit(response, "episodic", RAW,
                   lambda item: item.get("type") == "raw" and item.get("source_path") == RAW and type(item.get("snippet")) is str
                   and bool(item["snippet"]) and item["snippet"] in files[RAW].decode().lower())
    card = _hit(response, "knowledge", _card_path(recipe_id),
                    lambda item: item.get("type") == "strategy" and item.get("slug") == recipe_id
                    and type(item.get("body_preview")) is str and recipe_id in item["body_preview"]
                    and item["body_preview"].strip() in files[_card_path(recipe_id)].decode())
    receipt = {"schema_version": _RECEIPT, "scope": _SCOPE, "status": "recalled", "oks_version": oks.OKS_VERSION,
               "lookup_count": 1, "source": {**raw, "sha256": profile["sha256"], "header_view_sha256": _sha(files[RAW]),
                                              "locator": _header_reference(profile)["locator"]},
               "recipe": {**card, "id": recipe_id, "card_sha256": _sha(files[_card_path(recipe_id)])}}
    return Capture({**receipt, "receipt_sha256": fingerprint(receipt)}, files)


def _verify_candidates(receipt, files, profile, question, grant, *, audit_completed):
    adaptive, screen = is_adaptive_receipt(receipt), is_screening_receipt(receipt)
    deck = _receipt_deck(receipt)
    require(bool(profile.get("adaptive_association")) == adaptive and bool(profile.get("pearson_screening")) == screen, "EVIDENCE_CHANGED", "The saved private CSV card deck differs.")
    require(set(receipt) == {"schema_version", "scope", "status", "oks_version", "lookup_count", "source", "candidates",
                             "original_sha256", "query_sha256", "authorization_sha256", "conditions", "selection", "recipe", "receipt_sha256"}
            and receipt["scope"] == _SCOPE and receipt["oks_version"] == oks.OKS_VERSION and receipt["lookup_count"] == 1
            and type(question) is str and type(grant) is dict and receipt["original_sha256"] == profile["sha256"]
            and receipt["query_sha256"] == _sha(_query(question, adaptive=adaptive, screen=screen).encode()) and receipt["authorization_sha256"] == fingerprint(grant)
            and receipt["receipt_sha256"] == fingerprint({key: value for key, value in receipt.items() if key != "receipt_sha256"})
            and files == _reviewed_documents(profile, deck), "EVIDENCE_CHANGED", "The saved private CSV candidate index or receipt differs.")
    conditions = receipt["conditions"]
    require(type(conditions) is dict and set(conditions) == {"ridge_design", "audit_completed"}
            and type(conditions["ridge_design"]) is bool and conditions["audit_completed"] is audit_completed,
            "EVIDENCE_CHANGED", "The saved private CSV selection stage differs.")
    source = receipt["source"]
    if source is not None:
        require(type(source) is dict and type(source.get("rank")) is int and 1 <= source["rank"] <= oks.RECALL_LIMIT
                and source == _source_ref(source["rank"], profile, files),
                "EVIDENCE_CHANGED", "The saved private CSV original view differs.")
    rows = receipt["candidates"]
    require(type(rows) is list and len(rows) <= len(deck)
            and all(type(row) is dict and row.get("id") in deck and type(row.get("rank")) is int
                    and 1 <= row["rank"] <= oks.RECALL_LIMIT for row in rows)
            and len({row["id"] for row in rows}) == len({row["rank"] for row in rows}) == len(rows),
            "EVIDENCE_CHANGED", "The saved private CSV candidate ranks are invalid.")
    hits = [_card_ref(row["id"], row["rank"], files) for row in rows]
    if adaptive or screen:
        require(not conditions["ridge_design"] and not audit_completed, "EVIDENCE_CHANGED", "This card deck must start with an intake audit.")
        choose = _choose_screening if screen else _choose_adaptive
        candidates, recipe, selection = choose(hits, source, profile, grant)
    else:
        requested = _requested(question, profile)
        blocked = _requested_blockers(requested, question, profile, grant, conditions["ridge_design"], audit_completed=audit_completed)
        candidates, recipe, selection = _choose(hits, source, requested, blocked)
    require(rows == candidates and receipt["recipe"] == recipe and receipt["selection"] == selection
            and receipt["status"] == ("recalled" if recipe else "no_applicable_recipe"),
            "EVIDENCE_CHANGED", "The saved private CSV selection differs from its original ranked candidates.")


def _verify(receipt, files, profile, recipe_id, *, question=None, grant=None, audit_completed=False):
    if receipt == unavailable():
        require(files == {}, "EVIDENCE_CHANGED", "Unavailable private CSV OKS must have no captured view.")
        return
    if is_candidate_receipt(receipt):
        _verify_candidates(receipt, files, profile, question, grant, audit_completed=audit_completed)
        return
    require(type(receipt) is dict and set(receipt) == {"schema_version", "scope", "status", "oks_version", "lookup_count", "source", "recipe", "receipt_sha256"}
            and receipt["schema_version"] == _RECEIPT and receipt["scope"] == _SCOPE and receipt["status"] == "recalled"
            and receipt["oks_version"] == oks.OKS_VERSION and receipt["lookup_count"] == 1
            and receipt["receipt_sha256"] == fingerprint({key: value for key, value in receipt.items() if key != "receipt_sha256"})
            and files == _documents(profile, recipe_id), "EVIDENCE_CHANGED", "The saved private CSV schema view or receipt differs.")
    for entry in (receipt["source"], receipt["recipe"]):
        require(type(entry) is dict and type(entry.get("rank")) is int and 1 <= entry["rank"] <= oks.RECALL_LIMIT,
                "EVIDENCE_CHANGED", "Saved private CSV recall rank is invalid.")
    require(receipt["source"] == {"uri": "oks://" + RAW, "rank": receipt["source"]["rank"], "sha256": profile["sha256"],
                                  "header_view_sha256": _sha(files[RAW]), "locator": _header_reference(profile)["locator"]}
            and receipt["recipe"] == {"uri": "oks://" + _card_path(recipe_id), "rank": receipt["recipe"]["rank"], "id": recipe_id,
                                       "card_sha256": _sha(files[_card_path(recipe_id)])}, "EVIDENCE_CHANGED", "The saved private CSV binding differs.")


def persist(folder, capture, profile, recipe_id=None, **context):
    _verify(capture.receipt, capture.files, profile, recipe_id, **context)
    if not capture.files:
        return
    root = safe_path(folder / FOLDER)
    root.mkdir(mode=0o700, exist_ok=True)
    for name, raw in capture.files.items():
        path = safe_path(root / name)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_bytes_once(path, raw)


def verify_saved(folder, receipt, profile, recipe_id=None, **context):
    try:
        deck = _receipt_deck(receipt)
        names = ((RAW, *(_card_path(card) for card in deck)) if is_candidate_receipt(receipt)
                 else () if receipt == unavailable() else (RAW, _card_path(recipe_id)))
        files = {name: _read_file(safe_path(folder / FOLDER / name), _METADATA_LIMIT) for name in names}
    except (OSError, ResearchError):
        raise ResearchError("EVIDENCE_CHANGED", "The captured private CSV schema view is unavailable.") from None
    _verify(receipt, files, profile, recipe_id, **context)


def read_original(manager, request_id):
    """Return only the original CSV of the active project owning this native start."""
    from . import workbench_research_start as native

    record = native.read_record(manager, request_id)
    intent = record["intent"]
    project_id = intent["project_id"]
    profile = intent["selection"].get("project_private_csv")
    require(type(profile) is dict and project_id is not None, "ARTIFACT_NOT_FOUND", "No active project-private CSV original matches this request.")
    with manager._connect(readonly=True) as con:
        require(privacy.is_private_project(con, project_id), "EVIDENCE_CHANGED", "The private CSV project scope changed.")
        privacy.require_active_project(con, project_id)
        _, project = manager._project(con, project_id)
    raw = _read_file(safe_path(project.root / "source.json"), 2 * _MAX_CSV_BYTES)
    require(_sha(raw) == intent["selection"]["source_sha256"], "EVIDENCE_CHANGED", "The sealed private CSV packet changed.")
    value = tabular.load_source(raw)
    spec = value["spec"]
    require(spec["source_url"] == "urn:autoresearch:project-private-csv:" + intent["request_sha256"]
            and spec["provenance"]["origin_sha256"] == value["source"]["sha256"] == profile["sha256"],
            "EVIDENCE_CHANGED", "The sealed private CSV reference changed.")
    original = b64decode(value["source"]["bytes_base64"], validate=True)
    require(len(original) == profile["bytes"] and _sha(original) == profile["sha256"],
            "EVIDENCE_CHANGED", "The private CSV original differs from its recorded identity.")
    return original
