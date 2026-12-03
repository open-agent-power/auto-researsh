"""The fixed, publicly archived UCI Auto MPG source for the Workbench Ridge design."""
from base64 import b64decode, b64encode
from binascii import Error as Base64Error
import csv
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from . import tabular_quality_adapter as tabular
from .contracts import canonical
from .research_project import require


ENTRY_ID = "uci-auto-mpg-ridge"
SCHEMA = "local-oks-uci-auto-mpg-resolution-v1"
ARCHIVE_PATH = "assets/uci-auto-mpg.zip"
RAW_REFERENCE_PATH = "raw/uci-auto-mpg.md"
URL = "https://archive.ics.uci.edu/static/public/9/auto+mpg.zip"
ARCHIVE_SHA256 = "5fc1507522b73b8050d3aa45df51eefe1b666ae5f428a5f1347b6483339f1003"
ARCHIVE_BYTES = 14873
DATA_SHA256 = "48b830e11feee5572525f8f1691ddb9d38d3d7b7063edcd8fca672c2a5e17d8d"
NAMES_SHA256 = "f6ac336f3b11955d71adee2100faf30f8c1be20e6727476836d437d35804599c"
TABLE_SHA256 = "783305bb5d5715e3877a85bd726f79f18729e47b0e73b9a3c711ca00e3d87bd6"
SOURCE_SNAPSHOT = "56d65d045d0165608df569451034483e31687c1bc9f8945a0505554583cd6af2"
PACKET_SHA256 = "943d400734d618c39a538a285a5447f761d05458f2977be1d4bd7a2806702098"
FEATURES = ("displacement", "weight")
GROUPS = ("model_year",)
RIDGE_RECIPE = "workbench-ridge-validation-v1"
RIDGE_RANDOM = "data.ridge-random-validation"
RECIPES = ("tabular-quality-audit", RIDGE_RECIPE, "cited-document-source-review")
NAMES_ID = "uci-auto-mpg-names"
_PREDICTED_TARGET = re.compile(r"\b(?:predict(?:s|ed|ing)?|estimat(?:e|es|ed|ing))\s+(?=(?P<en>[^.!?;。！？；]+))|"
                               r"(?:预测|估计|目标(?:是|为))\s*(?=(?P<zh>[^。！？；，,]+))", re.I)
_TRAINING_MEAN_REFERENCE = re.compile(
    r"\b(?:compar(?:e|es|ed|ing)\s+(?:(?:it|the (?:model|results?|performance))\s+)?(?:with|to|against)|"
    r"against|versus|baseline of)\s+"
    r"(?:(?:always|simply)\s+)?predict(?:s|ed|ing)?\s+(?:the\s+)?"
    r"(?:training[- ]fold\s+(?:mean|average)|(?:mean|average)\s+from\s+(?:each|the)\s+training[- ]fold)\b"
    r"(?!\s*(?:of\b|\())", re.I)
_PURPOSE = re.compile(r"\bridge\s+(?:model|regression)\s+for\s+([^.!?;。！？；]+)", re.I)
_FUEL_TARGET = re.compile(r"^(?:the\s+)?(?:city[- ]cycle\s+)?(?:mpg\b|miles[- ]per[- ]gallon\b|fuel (?:economy|consumption)\b)|"
                          r"^(?:(?:汽车|车辆|城市(?:循环|工况)?)\s*)*(?:油耗|燃油(?:经济性|消耗)|每加仑英里)", re.I)
_DATASET_PREFIX = re.compile(r"^(?:the\s+)?(?:uci\s+)?auto[- ]mpg\b", re.I)
LOCATOR = {"kind": "text_lines", "value": "24-26"}
LICENSE = "UCI Auto MPG public dataset, DOI 10.24432/C5859H; original attribution in auto-mpg.names"
RAW_HEADING = "# UCI Auto MPG city-cycle fuel economy"
RAW_REFERENCE = (RAW_HEADING + "\n\nUCI Auto MPG public original archive and source description, DOI 10.24432/C5859H. "
                 "Reviewed Ridge cross-validation uses displacement and weight to predict miles per gallon, compares it against "
                 "the training fold mean, tests held-out model years and within-fold permutations, and reads auto-mpg.names lines 24–26.\n").encode()
CARD_TASKS = {RECIPES[0]: "Audit the frozen 398 rows before the UCI Auto MPG Ridge checks.",
              RECIPES[1]: "Cross-validate Ridge on displacement and weight against the training-fold mean, then use held-out model years and the saved-pairing control when authorized.",
              RECIPES[2]: "Read the pinned UCI Auto MPG city-cycle target description at lines 24–26 after the experiment checks."}


@dataclass(frozen=True)
class Entry:
    archive_path: str
    archive_sha256: str
    raw_reference_path: str
    raw_reference_sha256: str
    recipe_cards: tuple


def card_bytes(recipe):
    return (f'---\ntitle: UCI Auto MPG displacement weight Ridge {recipe}\ntype: strategy\narea: prediction\n'
            f'status: provisional\nsource_type: auto\ncreated: "2026-11-24"\n---\n'
            f'Reviewed UCI Auto MPG Ridge recipe {recipe}. {CARD_TASKS[recipe]}\n').encode()


def configured(entry):
    return (entry.archive_path == ARCHIVE_PATH and entry.archive_sha256 == ARCHIVE_SHA256
            and entry.raw_reference_path == RAW_REFERENCE_PATH and entry.raw_reference_sha256 == sha256(RAW_REFERENCE).hexdigest()
            and tuple((card.recipe_id, card.wiki_path, card.sha256) for card in entry.recipe_cards) == tuple(
                (recipe, f"wiki/prediction/strategies/{recipe}.md", sha256(card_bytes(recipe)).hexdigest()) for recipe in RECIPES))


# These public field terms describe the registered dataset. No document text,
# source name, catalog ID or recipe ID is added to a researcher's local query.
TOPIC_QUERY = "Predict city-cycle miles per gallon using engine displacement and vehicle weight; validate across model years."
_EN_ENGINE = r"(?:engine\s+)?displacement"
_EN_WEIGHT = r"(?:(?:vehicle|car)\s+)?weight"
_ZH_ENGINE = r"(?:发动机|引擎)?排量"
_ZH_WEIGHT = r"(?:车重|整车重量|车辆重量|汽车重量)"
_EN_TARGET = r"(?:(?:city[- ]cycle|urban[- ]cycle|city|urban)\s+)?(?:miles[- ]per[- ]gallon|mpg)|(?:city[- ]cycle|urban[- ]cycle)\s+fuel economy"
_ZH_TARGET = r"(?:市区|城市(?:循环|工况)?|市内)(?:每加仑(?:行驶)?(?:里程|英里数)|燃油经济性|MPG)"


def _either_order(first, second, separator):
    return rf"(?:{first}{separator}{second}|{second}{separator}{first})"


_EN_FEATURES = _either_order(_EN_ENGINE, _EN_WEIGHT, r"\s+(?:and|&)\s+")
_ZH_FEATURES = _either_order(_ZH_ENGINE, _ZH_WEIGHT, r"\s*(?:和|与|、)\s*")
_EN_PREDICTION = rf"(?:predict\s+(?:{_EN_TARGET})\s+(?:using|from|with)\s+{_EN_FEATURES}|" \
                 rf"(?:use|using)\s+{_EN_FEATURES}\s+to predict\s+(?:{_EN_TARGET})|can\s+{_EN_FEATURES}\s+predict\s+(?:{_EN_TARGET}))"
_EN_YEARS = r"(?:(?:cross[- ]validate|validate|test|evaluate)\s+(?:across|by|on|with|using)\s+(?:held[- ]out\s+)?model years?|" \
            r"(?:hold(?:ing)? out|leave out)\s+(?:entire\s+)?model years?)"
_ZH_PREDICTION = rf"(?:请)?(?:用|使用|根据|基于)\s*{_ZH_FEATURES}\s*(?:来)?预测\s*(?:{_ZH_TARGET})"
_ZH_YEARS = r"(?:按|按不同|留出)\s*(?:车型年份|车型年款|车辆型号年份)\s*(?:分组)?(?:进行|做)?(?:留组|交叉)?验证"
_TOPIC = re.compile(rf"(?:{_EN_PREDICTION}\s*(?:[;,?.]|\band\b)\s*{_EN_YEARS}"
                    rf"|{_ZH_PREDICTION}\s*(?:[，,；;。]|并)\s*{_ZH_YEARS})[。.!?？]?", re.I)


def topic_roles(question):
    """Recognize one complete public research design even without a named dataset."""
    if _TOPIC.fullmatch(question.strip()):
        return {"target": "mpg", "features": list(FEATURES), "groups": list(GROUPS)}
    return None


def requests_ridge_study(question):
    from .workbench_prediction_experiment import uci_objective_roles

    if topic_roles(question) is not None or uci_objective_roles(question) is not None:
        return True
    return (re.search(r"\bauto[- ]mpg\b", question, re.I) is not None
            and re.search(r"\bridge\b|岭回归", question, re.I) is not None
            and re.search(r"\bcross[- ]validat(?:e|ion|ed|ing)\b|\b(?:train|fit|evaluate|test) (?:an? |the )?"
                          r"(?:(?:ridge|regression|predictive|prediction)\b|model\b)|"
                          r"交叉验证|(?:训练|拟合|检验|评估).{0,8}(?:回归|模型)", question, re.I) is not None
            and re.search(r"\b(?:no|not|without|never|skip|avoid)\s+(?:\w+\s+){0,3}(?:ridge|train\w*|fit\w*|cross[- ]validat\w*)\b|"
                          r"(?:不要|无需|不做|禁止).{0,8}(?:训练|拟合|岭回归|交叉验证)", question, re.I) is None)


def matches_target(question):
    from .workbench_prediction_experiment import uci_objective_roles

    # Remove only the explicit comparison baseline. Independent target verbs in
    # the same sentence must still identify the approved fuel-economy outcome.
    targets = _TRAINING_MEAN_REFERENCE.sub(" ", question)
    return topic_roles(question) is not None or uci_objective_roles(question) is not None or (all(
            _FUEL_TARGET.match((match["en"] or match["zh"]).strip()) for match in _PREDICTED_TARGET.finditer(targets))
            and all(_FUEL_TARGET.match(subject.strip()) or _DATASET_PREFIX.match(subject.strip()) for subject in _PURPOSE.findall(question)))


def authorize(grant):
    return (tabular.TOOL_ID in grant["allowed_methods"] and RIDGE_RANDOM in grant["allowed_methods"]
            and grant.get("max_fit_attempts", 0) > 0 and grant["max_actions"] >= 2 and grant["max_tool_calls"] >= 2)


def _verified_members(archive):
    require(len(archive) == ARCHIVE_BYTES and sha256(archive).hexdigest() == ARCHIVE_SHA256,
            "OKS_ASSET_CHANGED", "The approved UCI Auto MPG archive differs.")
    with ZipFile(BytesIO(archive)) as compressed:
        data, names = compressed.read("auto-mpg.data"), compressed.read("auto-mpg.names")
    require(sha256(data).hexdigest() == DATA_SHA256 and sha256(names).hexdigest() == NAMES_SHA256,
            "OKS_ASSET_CHANGED", "The approved UCI data members differ.")
    return data, names


def capture(archive):
    """Project the same 398 reviewed rows and preserve the exact public description."""
    data, names = _verified_members(archive)
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("source_line", *GROUPS, *FEATURES, "mpg"))
    rows = data.decode("ascii").splitlines()
    for ordinal, line in enumerate(rows, 1):
        mpg, _, displacement, _, weight, _, year, _, _ = line.split(maxsplit=8)
        writer.writerow((ordinal, year, displacement, weight, mpg))
    table = stream.getvalue().encode("utf-8")
    require(len(rows) == 398 and sha256(table).hexdigest() == TABLE_SHA256,
            "OKS_WRONG_PACKET", "The UCI table differs from the approved physical-row projection.")
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "auto-mpg.csv",
            "dataset_label": "UCI Auto MPG city-cycle fuel economy", "source_url": URL, "license_note": LICENSE,
            "sample_unit": "one record in auto-mpg.data", "group_columns": list(GROUPS), "key_columns": ["source_line"],
            "numeric_columns": [*FEATURES, "mpg"], "target_column": "mpg", "target_unit": "miles per gallon",
            "missing_tokens": ["", "?"], "delimiter": ",", "provenance": {"origin_sha256": DATA_SHA256,
                "description": "Original auto-mpg.data fields 3 and 5 as features, 7 as group, 1 as target; retain all 398 rows in physical file order."}}
    with TemporaryDirectory() as space:
        folder = Path(space)
        (folder / "auto-mpg.csv").write_bytes(table)
        (folder / "spec.json").write_bytes((json.dumps(spec, ensure_ascii=False, indent=2) + "\n").encode())
        native = tabular.capture_source(folder)
    packet = canonical(native).encode("utf-8")
    require(native["snapshot_sha256"] == SOURCE_SNAPSHOT and sha256(packet).hexdigest() == PACKET_SHA256,
            "OKS_WRONG_PACKET", "The seal differs from the approved UCI projection.")
    return packet, names



def capture_association(archive):
    """Seal the 398 original row positions and observed horsepower/MPG values."""
    data, _ = _verified_members(archive)
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("source_line", "model_year", "horsepower", "mpg"))
    rows = data.decode("ascii").splitlines()
    for ordinal, line in enumerate(rows, 1):
        mpg, _, _, horsepower, _, _, year, _, _ = line.split(maxsplit=8)
        writer.writerow((ordinal, year, horsepower, mpg))
    require(len(rows) == 398, "OKS_WRONG_PACKET", "The approved UCI member must have 398 physical records.")
    spec = {"schema_version": "tabular-quality-spec-v1", "file": "auto-mpg.csv",
            "dataset_label": "UCI Auto MPG horsepower and city-cycle fuel economy", "source_url": URL,
            "license_note": LICENSE, "sample_unit": "one record in auto-mpg.data", "group_columns": ["model_year"],
            "key_columns": ["source_line"], "numeric_columns": ["horsepower", "mpg"], "target_column": "mpg",
            "target_unit": "miles per gallon", "missing_tokens": ["", "?"], "delimiter": ",",
            "provenance": {"origin_sha256": DATA_SHA256,
                "description": "Original auto-mpg.data fields 7, 4 and 1; retain physical line numbers, row order and literal missing tokens."}}
    with TemporaryDirectory() as space:
        folder = Path(space)
        (folder / "auto-mpg.csv").write_bytes(stream.getvalue().encode("ascii"))
        (folder / "spec.json").write_bytes(canonical(spec).encode("utf-8"))
        return canonical(tabular.capture_source(folder)).encode("utf-8")

def materials(packet, names):
    return {"source": {"sha256": PACKET_SHA256, "packet_base64": b64encode(packet).decode("ascii")},
            "knowledge_scope": {"document_id": None, "source_sha256": NAMES_SHA256},
            "evidence": {"sources": [{"id": NAMES_ID, "file_name": "auto-mpg.names.txt", "bytes_base64": b64encode(names).decode("ascii"),
                         "url": URL, "media_type": "text/plain", "license_note": LICENSE}],
                         "selections": [{"id": "city-cycle-target", "source_id": NAMES_ID, "locator": LOCATOR,
                                         "claim": "Read the original city-cycle target description."}],
                         "remaining_questions": ["Generalization beyond the saved model years needs independently gathered observations."]}}


def source_reference(uri):
    return {"archive_url": URL, "archive_sha256": ARCHIVE_SHA256, "original_member": "auto-mpg.names", "source_sha256": NAMES_SHA256,
            "uri": uri, "locator": LOCATOR, "native_packet_sha256": PACKET_SHA256, "table_sha256": TABLE_SHA256, "rows": 398}


def retained_materials_match(body):
    try:
        native = b64decode(body["source"]["packet_base64"], validate=True)
        names = b64decode(body["evidence"]["sources"][0]["bytes_base64"], validate=True)
    except (Base64Error, KeyError, IndexError, TypeError, ValueError):
        return False
    return (sha256(native).hexdigest() == PACKET_SHA256 and sha256(names).hexdigest() == NAMES_SHA256
            and {key: body[key] for key in ("source", "knowledge_scope", "evidence")} == materials(native, names))
