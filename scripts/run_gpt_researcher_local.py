"""Exercise GPT Researcher's local-document workflow with a fixed GovInfo excerpt."""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys

from search_govinfo import lexical, read_section, volume_sections


SUBJECT = "metropolitan transportation plan"
QUERY = f"Under 23 CFR Part 450, how often must an MPO review and update its {SUBJECT} in an air quality attainment area?"
UPSTREAM = "5cdad9cb434754188b78bd998df18dd8d502cf7e"
SOURCE = "19dc90f805a468e88a540ccdf6ac70b0e82f8d7b095012558c149c5b6fa7be5f"


def check_report(output):
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    receipt = json.loads((output / "receipt.json").read_text(encoding="utf-8"))
    if receipt["source_sha256"] != SOURCE or receipt["query"] != QUERY:
        raise ValueError("The saved report belongs to a different study")
    excerpts = {}
    for name, expected_digest in receipt["inputs"].items():
        contents = (output / "docs" / name).read_bytes()
        if hashlib.sha256(contents).hexdigest() != expected_digest:
            raise ValueError(f"The saved excerpt differs from the run input: {name}")
        excerpts[name] = contents.decode("ascii").splitlines()

    name, label = report.get("source"), report.get("paragraph")
    cited = excerpts.get(name, []) if isinstance(name, str) else []
    passage = next((line for line in cited[1:] if line.startswith(f"[{label}] ")), None)
    answer = report.get("answer")
    if report.get("status") != "answered" or not passage:
        reason = "missing_source_or_paragraph"
    elif SUBJECT.casefold() not in cited[0].casefold():
        reason = "source_subject_mismatch"
    elif not isinstance(answer, str) or not answer.strip() or answer.casefold() not in passage.casefold():
        reason = "answer_not_in_cited_paragraph"
    else:
        return {**report, "evidence": passage}
    return {"status": "waiting", "reason": reason, "rejected_source": name,
            "rejected_paragraph": label, "requested_evidence": QUERY}


def save_checked_report(output):
    result = check_report(output)
    (output / "checked-report.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


async def run(xml, output, withheld, phase_timeout=90):
    raw = xml.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE:
        raise ValueError("The GovInfo volume differs from the fixed 2025 source")
    sections = volume_sections(raw)
    docs = output / "docs"
    docs.mkdir(parents=True)
    documents = {}
    for number in (("450.326",) if withheld else ("450.324", "450.326")):
        source = read_section(number, sections)
        name = number + ".txt"
        text = "\n".join([f"23 CFR {number} {source['title']}",
                         *(f"[p{row['p']}] {row['text']}" for row in source["paragraphs"][:4])])
        text = text.replace("§", "section ").encode("ascii", "replace").decode("ascii")
        (docs / name).write_text(text, encoding="ascii")
        documents[name] = {"title": source["title"], "text": text}
    index = lexical.build_index(documents)
    searches = []
    connections = []

    class LocalDocumentSearch:
        def __init__(self, query, query_domains=None):
            self.query = query

        def search(self):
            hits = lexical.retrieve(self.query, index, "bm25")[:2]
            searches.append({"query": self.query, "hits": hits})
            return [{"title": name, "href": name, "body": documents[name]["text"]} for name in hits]

    def loopback_only(event, args):
        if event == "socket.connect":
            host, port = args[1][:2]
        elif event == "socket.getaddrinfo":
            host, port = args[:2]
        else:
            return
        allowed = (host, port) == ("127.0.0.1", 11434)
        connections.append({"event": event, "host": host, "port": port, "allowed": allowed})
        if not allowed:
            raise PermissionError(f"External connection during the local evaluation: {host}:{port}")

    os.environ.update({
        "DOC_PATH": str(docs.resolve()),
        "FAST_LLM": "ollama:qwen3:4b",
        "SMART_LLM": "ollama:qwen3:4b",
        "STRATEGIC_LLM": "ollama:qwen3:4b",
        "EMBEDDING": "ollama:qwen3-embedding:0.6b",
        "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
        "LLM_KWARGS": '{"reasoning": false, "num_ctx": 4096, "num_predict": 128, "seed": 42}',
        "TEMPERATURE": "0",
        "TOTAL_WORDS": "120",
        "MAX_ITERATIONS": "1",
        "IMAGE_GENERATION_ENABLED": "false",
        "MCP_STRATEGY": "disabled",
        "RETRIEVER": "tavily",
        "LANGSMITH_TRACING": "false",
        "LITELLM_LOCAL_MODEL_COST_MAP": "True",
    })
    os.environ.pop("SIMILARITY_THRESHOLD", None)
    sys.addaudithook(loopback_only)
    from gpt_researcher import GPTResearcher
    from gpt_researcher.prompts import PromptFamily

    class LocalCitationPrompts(PromptFamily):
        def pretty_print_docs(self, excerpts, top_n=None):
            for excerpt in excerpts:
                name = excerpt.metadata.get("source") or excerpt.metadata.get("url")
                if name in documents:
                    excerpt.metadata.update(source=name, title=documents[name]["title"])
            return super().pretty_print_docs(excerpts, top_n)

    researcher = GPTResearcher(query=QUERY, report_source="local", verbose=False,
                               agent="Transportation Researcher",
                               role="Use only the fixed regulatory excerpts supplied with the task.")
    researcher.retrievers = [LocalDocumentSearch]
    researcher.prompt_family = LocalCitationPrompts(researcher.cfg)
    researcher.cfg.llm_kwargs["format"] = {
        "type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 1,
    }
    try:
        context = await asyncio.wait_for(researcher.conduct_research(), phase_timeout)
        (output / "context.txt").write_text(str(context), encoding="utf-8")
        if not context:
            raise RuntimeError("Upstream returned no research context")
        researcher.cfg.llm_kwargs.update(format="json", num_predict=320)
        report = await asyncio.wait_for(researcher.write_report(
            custom_prompt=f"Research question: {QUERY}\n"
                          "Return one JSON object with keys status, answer, source, and paragraph. "
                          "Use status answered and the context's exact filename and paragraph label "
                          "only if it directly supports the answer. Otherwise use status missing, "
                          "null for source and paragraph, and say what evidence is missing. /no_think"
        ), phase_timeout)
        (output / "report.txt").write_text(report, encoding="utf-8")
        result = json.loads(report)
        (output / "report.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    finally:
        (output / "receipt.json").write_text(json.dumps({
            "upstream_commit": UPSTREAM, "source_sha256": SOURCE, "query": QUERY,
            "withheld": withheld, "provider": "ollama", "searches": searches,
            "phase_timeout_seconds": phase_timeout,
            "inputs": {name: hashlib.sha256((docs / name).read_bytes()).hexdigest()
                       for name in documents},
            "socket_connections": connections,
        }, indent=2) + "\n", encoding="utf-8")
    save_checked_report(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--xml", type=Path)
    parser.add_argument("--withheld", action="store_true")
    parser.add_argument("--phase-timeout", type=int, default=90, help="Seconds allowed for each local planning or report phase (1..600).")
    arguments = parser.parse_args()
    if not 1 <= arguments.phase_timeout <= 600:
        parser.error("--phase-timeout must be between 1 and 600 seconds")
    if arguments.withheld and not arguments.xml:
        parser.error("--withheld requires --xml")
    if arguments.xml:
        asyncio.run(run(arguments.xml, arguments.output, arguments.withheld, arguments.phase_timeout))
    else:
        save_checked_report(arguments.output)
