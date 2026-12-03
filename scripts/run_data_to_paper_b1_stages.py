"""Replay three reviewed B1 code blocks from the pinned public console archive."""

import argparse
from functools import partial
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
import re
import socket
import subprocess
import sys
from unittest.mock import patch

from inspect_data_to_paper_archive import member_assets, source_bytes
from workbench_evidence_requests import save


HISTORICAL = "b8a4e7075774920341fa501fe56dbb2c0df3b783"
STAGES = (
    ("data_exploration_code", 6, "import pandas as pd", "6fe82d4d3ed04e04bf5c0f8f6f9bc0e900d72090d573b9f05d1061d5d7de53f9"),
    ("data_analysis_code", 12, "# IMPORT", "f9e74760d8f0950a3c03558f5cd7640c3de475c3df3e61b484179bc2801e6973"),
    ("data_to_latex_code", 12, "# IMPORT", "4aacc14ddcad4733e89e1a940c1009209b7db4867ebc18cb887a3ba8ff3cc838"),
)


class ConsoleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "pre" and dict(attrs).get("class") == "ansi2html-content":
            self.inside = True

    def handle_endtag(self, tag):
        if tag == "pre":
            self.inside = False

    def handle_data(self, data):
        if self.inside:
            self.parts.append(data)


def read_code(text, name, number, first_line, expected_sha):
    pattern = (rf"(?m)^\[{number}\] =+ SURROGATE \{{Performer\}} -> {name} =+\n"
               rf"Here is the code to perform the analysis\.\nIt creates the files?.*?\n"
               rf"({re.escape(first_line)}[\s\S]*?)^={{30,}}$")
    matches = re.findall(pattern, text)
    if len(matches) != 1 or sha256(matches[0].encode()).hexdigest() != expected_sha:
        raise ValueError(f"The reviewed archived code changed: {name}.")
    return matches[0]


def run_stage(runner, step, work, code, inputs, runtime_objects=None):
    fields = step.__dataclass_fields__
    recorder = runner(run_folder=work, allowed_read_files=inputs,
                      output_file_requirements=fields["output_file_requirements"].default,
                      additional_contexts=fields["additional_contexts"].default_factory(),
                      runtime_available_objects=runtime_objects or {})
    result, issues, _, error = recorder.run_code(code=code)
    if error is not None or issues:
        raise RuntimeError(f"The historical runner stopped at {step.__name__}: {error or issues}")
    return result.created_files.get_created_content_files_to_contents(is_clean=False)


def compile_table(tex, stem, *, output):
    from data_to_paper.latex.latex_doc import LatexDocument

    return LatexDocument().compile_table(tex, file_stem=stem, output_directory=output)


def execute(archive, inputs, historical, output):
    original_log = source_bytes(archive, "runB1.html")
    original_paper = source_bytes(archive, "manuscriptB1.pdf")
    parser = ConsoleText()
    parser.feed(original_log.decode().replace("\r\n", "\n"))
    transcript = "".join(parser.parts)
    codes = [read_code(transcript, *step) for step in STAGES]
    members, edges = member_assets(archive, inputs)
    pin = subprocess.check_output(["git", "-C", str(historical), "rev-parse", "HEAD"], text=True).strip()
    if pin != HISTORICAL or subprocess.run(["git", "-C", str(historical), "diff", "--quiet", "HEAD", "--",
                                            "data_to_paper"], check=False).returncode:
        raise ValueError("Use the clean pinned historical data-to-paper checkout.")

    sys.path.insert(0, str(historical / "data_to_paper"))
    from data_to_paper.research_types.scientific_research.coding_steps import (
        CreateLatexTablesCodeProductsGPT, CreateTableDataframesCodeProductsGPT, DataExplorationCodeProductsGPT,
    )
    from data_to_paper.research_types.scientific_research.table_debugger import UtilsCodeRunner
    from data_to_paper.run_gpt_code.code_runner import CodeRunner
    import fitz

    output.mkdir(parents=True)
    work = output / "work"
    compiled = output / "compiled"
    work.mkdir()
    compiled.mkdir()
    data_names = ("congress_members.csv", "congress_edges.dat")
    for name, data in zip(data_names, (members["repository"], edges)):
        (work / name).write_bytes(data)
    for stage, code in zip(STAGES, codes):
        (output / (stage[0] + ".py")).write_text(code, encoding="utf-8")

    def deny_connection(*args, **kwargs):
        raise AssertionError("Recorded B1 code may not make network connections.")

    with patch.object(socket.socket, "connect", deny_connection), patch.object(socket.socket, "connect_ex", deny_connection):
        explored = run_stage(CodeRunner, DataExplorationCodeProductsGPT, work, codes[0], data_names)
        analyzed = run_stage(CodeRunner, CreateTableDataframesCodeProductsGPT, work, codes[1], data_names)
        tables = run_stage(UtilsCodeRunner, CreateLatexTablesCodeProductsGPT, work, codes[2],
                           ("table_1.pkl", "table_2.pkl"), {"compile_to_pdf_func": partial(compile_table, output=compiled)})

    recorded_exploration, = re.findall(r'"data_exploration\.txt":\n```output\n([\s\S]+?)\n```', transcript)
    exploration = explored["data_exploration.txt"]
    if recorded_exploration != exploration.rstrip("\n"):
        raise ValueError("Exploration output differs from the archived output block.")
    (output / "data_exploration.txt").write_text(exploration, encoding="utf-8")

    contingency = analyzed["table_1.pkl"].to_numpy().tolist()
    statistic = float(analyzed["table_2.pkl"]["Chi-square statistic"].iat[0])
    p_value = analyzed["table_2.pkl"]["p-value"].iat[0]
    p_value = float(getattr(p_value, "value", p_value))
    observations = analyzed["additional_results.pkl"]["Total number of observations"]
    with fitz.open(stream=original_paper, filetype="pdf") as published:
        paper_table = published[2].get_text()
        paper_appendix = published[14].get_text()
    if (contingency != [[10115, 472], [1139, 1563]] or round(statistic) != 4727 or p_value != 0.0
            or observations != 13289 or not all(str(value) in paper_table for value in (10115, 472, 1139, 1563))
            or "4.73 × 103" not in paper_table or "'Chi-square statistic': 4727" not in paper_appendix):
        raise ValueError("The historical analytical output differs from the archived B1 values.")

    compiled_pages = {}
    for name, source in tables.items():
        (output / name).write_text(source, encoding="utf-8")
        pdf = compiled / (Path(name).stem + ".pdf")
        with fitz.open(pdf) as document:
            compiled_pages[pdf.name] = len(document)
    if compiled_pages != {"table_1.pdf": 1, "table_2.pdf": 1}:
        raise ValueError("The two historical LaTeX tables did not compile into separate one-page PDFs.")

    return save(output / "stage-receipt.json", {
        "scope": "three archived B1 accepted code stages, independent of complete provider replay",
        "historical_runner_commit": HISTORICAL, "archive_log_sha256": sha256(original_log).hexdigest(),
        "archive_paper_sha256": sha256(original_paper).hexdigest(),
        "archived_stage_code_sha256": {name: digest for name, _, _, digest in STAGES},
        "input_sha256": {data_names[0]: sha256(members["repository"]).hexdigest(),
                         data_names[1]: sha256(edges).hexdigest()},
        "exploration_matches_archive": True, "table_1": contingency, "chi_squared": statistic,
        "p_float": p_value, "observations": observations, "compiled_pdf_pages": compiled_pages,
        "verified_against_published_pages": [3, 15],
    })


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("archive", "inputs", "historical", "output"):
        cli.add_argument("--" + name, type=Path, required=True)
    args = cli.parse_args()
    execute(args.archive.resolve(), args.inputs.resolve(), args.historical.resolve(), args.output.resolve())
