"""Check both published Social Network manuscripts against their original archive."""

import argparse
from collections import Counter
from csv import DictReader
from hashlib import sha1
from io import BytesIO, StringIO
from math import exp, isclose
from pathlib import Path
import re
from zipfile import ZipFile

from scipy.stats import chi2_contingency

from run_data_to_paper_social_trace import INPUTS, blob
from workbench_evidence_requests import save


BLOBS = {"manuscriptB-v0.pdf": "02896ac500eda24908a64775980ee6b646b1cf3c",
         "manuscriptB1.pdf": "7e941e45edc1b20b2aea3469069ced7fb1dc45e2",
         "runB1.html": "11c73772bae44cfc72bcfa62412e687f048b390f",
         "datasetB.zip": "5aba07bc8f5484e20278358222a8551457e0fa57"}
WATERMARK = "Created by data-to-paper (AI)"


def source_bytes(root, name):
    raw = (root / name).read_bytes()
    identity = sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()
    if identity != BLOBS[name]:
        raise ValueError(f"The published blob changed: {name}")
    return raw


def link_report(doc):
    names = doc.named_destinations
    links = []
    for i, page in enumerate(doc.pages, start=1):
        for ref in page.get("/Annots", []):
            item = ref.get_object()
            action = item.get("/A", {})
            if item.get("/Subtype") == "/Link" and action.get("/S") == "/GoTo":
                anchor = str(action["/D"])
                target = doc.get_destination_page_number(names[anchor]) + 1 if anchor in names else None
                links.append({"page": i, "anchor": anchor, "target_page": target,
                              "rect": [float(number) for number in item["/Rect"]]})
    return {"pages": len(doc.pages), "named_destinations": len(names), "goto_links": len(links),
            "unresolved_goto": sum(link["target_page"] is None for link in links),
            "watermark_text_pages": [i for i, page in enumerate(doc.pages, start=1) if WATERMARK in page.extract_text()],
            "links": links}


def chamber_statistics(members, edges):
    chambers = ("House", "Senate")
    edge_counts = Counter((members[sender]["Chamber"], members[receiver]["Chamber"]) for sender, receiver in edges)
    observed = [[edge_counts[sender, receiver] for receiver in chambers] for sender in chambers]
    statistic, p, dof, _ = chi2_contingency(observed)
    expected = [[sum(observed[i]) * sum(row[j] for row in observed) / len(edges) for j in range(2)] for i in range(2)]
    independent = sum(max(0, abs(observed[i][j] - expected[i][j]) - 0.5)**2 / expected[i][j]
                      for i in range(2) for j in range(2))
    if not isclose(statistic, independent, rel_tol=1e-12):
        raise ValueError("The independent formula differs from the B1 statistical calculation.")
    return {"chambers_source_and_target": chambers, "table_1": observed, "chi_squared_yates": float(statistic),
            "degrees_of_freedom": int(dof), "p_float": float(p), "p_underflow": float(p) == 0.0}


def member_assets(root, project):
    with ZipFile(BytesIO(source_bytes(root, "datasetB.zip"))) as dataset:
        supplement = dataset.read("congress.csv")
        edge_bytes = dataset.read("congress_edges.dat")
    datasets = {}
    for name, identity in INPUTS.items():
        path = project / name
        if blob(path) != identity:
            raise ValueError(f"The pinned project input changed: {path}")
        with ZipFile(path) as z:
            member, = [path_in_zip for path_in_zip in z.namelist() if Path(path_in_zip).name == path.stem]
            datasets[path.stem] = z.read(member)
    if datasets["congress_edges.dat"] != edge_bytes:
        raise ValueError("The two versions no longer share their recorded edge bytes.")
    return {"supplement": supplement, "repository": datasets["congress_members.csv"]}, edge_bytes


def inspect(root, project):
    from pypdf import PdfReader

    early = PdfReader(BytesIO(source_bytes(root, "manuscriptB-v0.pdf")))
    later = PdfReader(BytesIO(source_bytes(root, "manuscriptB1.pdf")))
    archived_run = source_bytes(root, "runB1.html").decode("utf-8")
    raw, edge_bytes = member_assets(root, project)
    members, project_members = (list(DictReader(StringIO(raw[key].decode("utf-8-sig")))) for key in ("supplement", "repository"))
    edges = [tuple(int(value) for value in row.split()) for row in edge_bytes.splitlines() if row.strip()]
    vertices = {node for edge in edges for node in edge}
    if not all(len(edge) == 2 for edge in edges) or not vertices <= set(range(min(len(members), len(project_members)))):
        raise ValueError("The published edge data do not have the expected row-index endpoints.")
    project_stats = chamber_statistics(project_members, edges)
    supplement_stats = chamber_statistics(members, edges)
    published = re.search(r"\nHouse of Representatives (\d+) (\d+)\nSenate (\d+) (\d+)\n", later.pages[2].extract_text())
    if not published or [v for row in project_stats["table_1"] for v in row] != [int(v) for v in published.groups()]:
        raise ValueError("The pinned project inputs no longer reproduce B1 Table 1.")
    if round(project_stats["chi_squared_yates"]) != 4727 or not project_stats["p_float"] < 1e-6:
        raise ValueError("The matching member bytes no longer reproduce B1's reported chi-square value.")

    early_links, later_links = link_report(early), link_report(later)
    claim, = [link for link in early_links["links"] if link["anchor"] == "R0a" and link["page"] == 3]
    code_link, = [link for link in early_links["links"] if link["page"] == claim["target_page"]
                  and link["anchor"] == "code-Data Analysis-additional-results-pkl"]
    calculation, = [link for link in early_links["links"] if link["anchor"] == "results0"]
    label_y = claim["rect"][1]
    claim_line = []

    def locate_count(text, _cm, tm, _font, _size):
        if abs(float(tm[5]) - label_y) < 6 and "13289 Congress-member" in text:
            claim_line.append(text)

    early.pages[claim["page"] - 1].extract_text(visitor_text=locate_count)
    result_page = early.pages[claim["target_page"] - 1].extract_text()
    counts = [int(re.search(r"{}\W+(\d+)".format(label), result_page).group(1))
              for label in ("Total number of observations", "Number of members", "Number of interactions")]
    interaction_page = early.get_destination_page_number(early.named_destinations["R2a"]) + 1
    code_text = "".join(early.pages[code_link["target_page"] - 1].extract_text().split())
    calculation_text = " ".join(early.pages[calculation["target_page"] - 1].extract_text().split())
    if (not claim_line or counts != [len(edges), len(vertices), len(edges)] or interaction_page != claim["target_page"]
            or code_text.count("df_edges.shape[0]") < 2 or "exp(1.59) = 4.904" not in calculation_text):
        raise ValueError("The published claim, distinct result anchors, code section or arithmetic differ.")
    if early_links["unresolved_goto"] or later_links["unresolved_goto"] != later_links["goto_links"]:
        raise ValueError("The two archive versions no longer have the recorded link behavior.")
    if not early_links["pages"] == len(early_links["watermark_text_pages"]) == len(later_links["watermark_text_pages"]) == later_links["pages"]:
        raise ValueError("A published page is missing its original watermark text.")
    return {"blobs": BLOBS, "v0_manuscript": early_links, "main_B1_manuscript": later_links,
            "data": {"member_table_rows": len(members), "active_endpoints": len(vertices),
                     "edge_records": len(edges), "unique_directed_pairs": len(set(edges))},
            "main_B1_statistics": {"repository_members": project_stats, "supplement_members": supplement_stats,
                                   "repository_member_count": len(project_members), "identical_edge_bytes": True,
                                   "scope": "Reproduced arithmetic. Identity of the historical run input and edge independence are unverified."},
            "claim_chain": {"claim_page": claim["page"], "claim_quantity": "interactions", "recorded_value": counts[2],
                            "linked_result_anchor": "R0a", "linked_result_label": "Total number of observations",
                            "requested_result_anchor": "R2a", "result_page": claim["target_page"],
                            "code_anchor": code_link["anchor"], "code_page": code_link["target_page"],
                            "calculation_page": calculation["target_page"], "exp_1_59": exp(1.59)},
            "run_B1_mentions_later_title": "Discovering Communication Patterns" in archived_run,
            "run_B1_mentions_v0_title": "Polarization and Proximity" in archived_run}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--project-inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = save(args.output, inspect(args.archive, args.project_inputs))
    print(result["data"], result["claim_chain"])
