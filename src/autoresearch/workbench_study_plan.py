"""Evidence-driven decisions for a longer native study on a reviewed source."""

import copy
import re

from . import grouped_quality_adapter as grouped, method_registry as registry, tabular_quality_adapter as tabular
from .contracts import fingerprint
from . import project_design


_GROUP = re.compile(r"\b(?:groups?|grouped|grouping|batches|batch|concentrat\w*)\b|分组|组别|批次|集中", re.I)
_ASSOCIATION = re.compile(r"\b(?:correlat\w*|associations?|pearson)\b|相关|关联", re.I)
# Certify only questions whose *entire* objective can be checked by the two registered observations.
# Other phrasings can still run all the relevant checks and return a checkpoint.
_CATALOG_CONTEXT = re.compile(r"\b(?:in|of|from) (?:the )?(?:20\d{2} )?(?:govinfo )?(?:cfr |code of federal regulations )?"
                              r"title \d+[, ]+(?:vol(?:ume)?\.? )\d+(?: xml)?", re.I)
_HEADING_CLAUSE = re.compile(r"(?:is section (?:marked |listed as )?reserved|"
                             r"(?:what is|verify|confirm|check|find) (?:the )?(?:original |recorded )?heading (?:of|for) section|"
                             r"(?:verify|confirm|check) (?:that |whether )?section is (?:marked )?reserved|what heading does section (?:show|carry)|"
                             r"does section carry a reserved heading)")
_GROUP_CLAUSE = re.compile(r"(?:where do|in which (?:recorded )?groups do) (?:the )?(?:direct )?paragraph counts? zeros "
                           r"concentrate(?: (?:in|by|among) (?:the )?(?:pinned volume s |volume s )?(?:recorded )?group labels)?|"
                           r"in which (?:recorded )?groups? are zero (?:direct )?paragraph counts? concentrated")
_ZH_HEADING = re.compile(r"(?:请)?(?:(?:核对|核实|验证|确认)?(?:第)?section(?:条)?(?:的原文标题|的标题)?"
                         r"(?:是否|是不是)(?:标(?:为|记为|注为))?(?:reserved|保留(?:条款)?)|(?:第)?section(?:条)?的(?:原文)?标题是什么)")
_ZH_GROUP = re.compile(r"(?:直接)?段落计数为(?:零|0)的(?:条目|章节|记录)?(?:在(?:本卷)?(?:记录的)?组别标签中)?"
                       r"(?:集中|分布)在(?:哪些|哪几个)(?:记录的)?(?:组别标签|分组|组别|组)")
_ZERO = re.compile(r"\bzeros?\b|零值|零计数", re.I)


def _structural_scope(question, source):
    if not source or not source.get("section"):
        return False
    normalized = _CATALOG_CONTEXT.sub(" ", question.lower())
    normalized, count = re.subn(r"(?:§+\s*|\b(?:section|sec\.)\s+)" + re.escape(source["section"]) + r"(?!\d|\.\d)",
                                 "section", normalized)
    normalized, chinese_count = re.subn(r"第\s*" + re.escape(source["section"]) + r"\s*条", "section", normalized)
    if count + chinese_count != 1:
        return False
    if re.search(r"[\u3400-\u9fff]", normalized):
        normalized = re.sub(r"\s+", "", normalized)
        archive = re.search(r"/CFR/(\d{4})/title-(\d+)/CFR-\1-title\2-vol(\d+)\.xml$", source.get("archive_url", ""))
        if archive:
            year, title, volume = archive.groups()
            normalized = re.sub(rf"(?:在|按|根据)?{year}年(?:版)?govinfo(?:的)?cfr第{title}篇第{volume}卷(?:xml)?(?:中|里)?[，,：:]?",
                                "", normalized)
        clauses = re.split(r"(?:[，,]?(?:并(?:且)?|以及)|[，,？?])", normalized.strip("。？?，,"))
        clauses = [c for c in clauses if c]
        return bool(clauses and _ZH_HEADING.fullmatch(clauses[0]) and
                    (len(clauses) == 1 or (len(clauses) == 2 and _ZH_GROUP.fullmatch(clauses[1]))))
    normalized = re.sub(r"[^\w]+", " ", normalized).strip()
    clauses = normalized.split(" and ")
    return bool(_HEADING_CLAUSE.fullmatch(clauses[0]) and
                (len(clauses) == 1 or (len(clauses) == 2 and _GROUP_CLAUSE.fullmatch(clauses[1]))))


def create(body, state, library):
    question = body["question"]
    primary = registry.primary_id(state)
    source = (library or {}).get("source")
    group_requested = primary == tabular.TOOL_ID and bool(_GROUP.search(question))
    association_requested = primary == tabular.TOOL_ID and bool(_ASSOCIATION.search(question))
    verify_source = bool(library or body["evidence"] or body["knowledge_scope"] or body["source_receipt_sha256s"])
    design = project_design.current(state)
    if design and design["resource"]["id"] == "workbench-ridge-validation-v1" and body["mode"] == "adaptive":
        return {"schema_version": "workbench-study-plan-v1", "question": question, "primary": primary,
                "scope": "out_of_fold_ridge_validation", "design_ref": design["request_id"],
                "checks": [primary] + [project_design.CHECK_METHODS[check] for check in design["resource"]["checks"]]
                          + ([registry.SOURCE] if verify_source else []),
                "verify_source": verify_source, "source_snapshot_sha256": state["source_snapshot_sha256"]}
    heading_goal = _structural_scope(question, source)
    return {"schema_version": "workbench-study-plan-v1", "question": question, "primary": primary,
            "scope": "govinfo_heading_and_observed_counts" if heading_goal else "reviewed_research_checks",
            "group_requested": group_requested, "association_requested": association_requested,
            "verify_source": verify_source, "catalog_source": source,
            "checks": [primary] + ([grouped.TOOL_ID] if group_requested else [])
                      + ([registry.NUMERIC] if association_requested else []) + ([registry.SOURCE] if verify_source else []),
            "source_snapshot_sha256": state["source_snapshot_sha256"]}


def _completed(state, method):
    return next((a for a in state["actions"] if a["command"] == method and a["status"] == "completed"), None)


def _audit(state, plan):
    first = _completed(state, plan["primary"])
    return next((obs for obs in first["observations"] if obs.get("kind") == "tabular_quality_audit"), {}) if first else {}


def _has_group_event(audit, question):
    columns = audit.get("profile", {}).get("numeric_columns", [])
    words = " " + re.sub(r"[\W_]+", " ", question.casefold()).strip() + " "
    words = re.sub(r"\bcounts\b", "count", words)
    named = [col for col in columns if " " + re.sub(r"[\W_]+", " ", col["name"].casefold()) + " " in words]
    if "段落计数" in question:
        named += [col for col in columns if col["name"] == "paragraph_count"]
    asks_about_zeros = _ZERO.search(question) or re.search("计数为[零0]", question)
    kinds = ("zero",) if asks_about_zeros else ("zero", "empty", "declared_missing", "invalid_numeric", "nonfinite")
    return any(col["counts"].get(kind, 0) > 0 for col in (named or columns) for kind in kinds)


def _observed_sources(state, receipts):
    return [a for a in state["evidence_actions"] if a["status"] == "completed" and a["receipt_snapshot_sha256"] in receipts]


def next_check(state, record, context, receipts):
    plan = record["research_plan"]
    if plan["primary"] != tabular.TOOL_ID:
        return None
    audit = _audit(state, plan)
    # The initial numerical results, rather than the upload alone, qualify the next computation.
    if plan["group_requested"] and _has_group_event(audit, plan["question"]) and not _completed(state, grouped.TOOL_ID):
        return grouped.TOOL_ID, "tabular-group-first", "The audit found zero or missing values. Check their distribution across the recorded groups."
    if plan["association_requested"] and not _completed(state, registry.NUMERIC):
        return registry.NUMERIC, "tabular-numeric-association", "The question asks for an association. Test it against the saved numeric observations."
    if plan["verify_source"] and not _observed_sources(state, receipts):
        return registry.SOURCE, "cited-document-source-review", "Check the outstanding source claim in the authorized original after the numerical work."
    return None


def assessment(state, record, receipts):
    plan = record["research_plan"]
    primary = _completed(state, plan["primary"])
    if primary is None:
        return None
    checked = [primary]
    audit = _audit(state, plan)
    if plan["group_requested"] and _has_group_event(audit, plan["question"]):
        result = _completed(state, grouped.TOOL_ID)
        if result is None:
            return None
        checked.append(result)
    if plan["association_requested"]:
        result = _completed(state, registry.NUMERIC)
        if result is None:
            return None
        checked.append(result)
    reads = _observed_sources(state, receipts)
    if plan["verify_source"] and not reads:
        return None
    checked.extend(reads)
    source = plan["catalog_source"]
    cited = None
    if source:
        for action in reads:
            for obs in action["observations"]:
                if obs.get("kind") != "source_observed" or obs.get("exact_text", "").strip() != source["quote"].strip():
                    continue
                cited = next((ref for ref in obs["evidence_refs"]
                              if ref["source_sha256"] == source["source_sha256"] and ref["locator"] == source["locator"]), None)
                if cited:
                    break
            if cited:
                break
    complete = bool(cited and plan["scope"] == "govinfo_heading_and_observed_counts")
    findings = {}
    if cited:
        findings["heading"] = {"section": source["section"], "text": source["quote"], "citation": cited}
    if audit:
        profile = audit["profile"]
        findings["rows"] = profile["rows"]
        findings["numeric_zero_counts"] = {item["name"]: item["counts"]["zero"] for item in profile["numeric_columns"]}
    group = _completed(state, grouped.TOOL_ID)
    if group is not None:
        columns = group["observations"][0]["summary"]["numeric_columns"]
        findings["grouped_zeros"] = {col["name"]: copy.deepcopy(col["concentration"]["zero"]) for col in columns}
    return {"schema_version": "workbench-study-outcome-v1", "status": "answered" if complete else "checkpoint",
            "scope": plan["scope"], "action_ids": [a["id"] for a in checked], "findings": findings,
            "limitations": (["Counts refer to recorded fields and group labels. Interpreting their meaning requires independent evidence."] if audit else ["These checks cover the registered dataset and cited originals. Broader conclusions require additional evidence."])}


def add_catalog_labels(project, state, outcome):
    # Only decode aggregate IDs for the verified public catalog source. Generic and private groups remain opaque.
    if not outcome["findings"].get("grouped_zeros") or outcome["scope"] != "govinfo_heading_and_observed_counts":
        return
    packet = project._source(state)
    spec, _, (header, rows, _) = tabular._checked(packet)
    positions = [header.index(name) for name in spec["group_columns"]]
    labels = {}
    for row, _ in rows:
        key = tuple(row[i] for i in positions)
        if key not in labels:
            labels[key] = "group-" + fingerprint(list(key))
    by_id = {group_id: list(key) for key, group_id in labels.items()}
    for summary in outcome["findings"]["grouped_zeros"].values():
        summary["top_groups"] = [dict(item, recorded_labels=by_id[item["group_id"]]) for item in summary["top_groups"]]
