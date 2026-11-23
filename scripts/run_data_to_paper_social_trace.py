"""Run the pinned data-to-paper trace and replay functions on its social-network example."""

import argparse
import csv
from dataclasses import replace
from hashlib import sha1
import io
from importlib.metadata import version
import json
from pathlib import Path
from zipfile import ZipFile


COMMIT = "81df14c4b9600466e645c3b2b336cc54daa3df3a"
INPUTS = {
    "congress_edges.dat.zip": "b3a8c3e7e547b1ee04a7513d743fa932acec21fa",
    "congress_members.csv.zip": "2d0277c1ae319857c1ec9d0a95021ef18473a4f9",
}
ORIGINAL_CODE = {
    "referencable_text": "c0aa716da78f64c7dc4d0bc3af1b6dd28039fb40",
    "replay": "d62ba85957a13fb4a60bebe270b821c54f39ba78",
}


def blob(path):
    contents = path.read_bytes()
    return sha1(f"blob {len(contents)}\0".encode() + contents).hexdigest()


def count_graph(inputs):
    texts = {}
    for filename, identity in INPUTS.items():
        path = inputs / filename
        if blob(path) != identity:
            raise ValueError(f"The pinned social-network input changed: {filename}")
        with ZipFile(path) as archive:
            name, = [name for name in archive.namelist() if Path(name).name == path.stem]
            texts[path.stem] = archive.read(name).decode("utf-8-sig")
    members = list(csv.DictReader(io.StringIO(texts["congress_members.csv"])))
    edges = [tuple(map(int, entry.split())) for entry in texts["congress_edges.dat"].splitlines()]
    if (any(len(edge) != 2 for edge in edges)
            or any(not 0 <= vertex < len(members) for edge in edges for vertex in edge)):
        raise ValueError("The frozen edge endpoints do not correspond to the supplied member row range.")
    return {"member records": len(members), "edge records": len(edges),
            "distinct directed pairs": len(set(edges)), "members appearing in an edge": len({v for e in edges for v in e})}


def execute(inputs, output):
    from data_to_paper.base_steps.base_products_conversers import CheckReferencedNumericReviewBackgroundProductsConverser
    from data_to_paper.code_and_output_files import referencable_text
    from data_to_paper.code_and_output_files.ref_numeric_values import (
        HypertargetFormat, HypertargetPosition, ReferencedValue, find_hyperlinks, find_numeric_values,
    )
    from data_to_paper.conversation.actions_and_conversations import Actions, ActionsAndConversations, Conversations
    from data_to_paper.conversation.conversation_manager import ConversationManager
    from data_to_paper.conversation import replay
    import networkx as nx

    if (version("data-to-paper") != "1.1.22"
            or any(blob(Path(module.__file__)) != ORIGINAL_CODE[module.__name__.rsplit(".", 1)[1]]
                   for module in (referencable_text, replay))):
        raise ValueError("Use the pinned data-to-paper source distribution.")
    counts = count_graph(inputs)
    with ZipFile(inputs / "congress_edges.dat.zip") as archive:
        member, = [name for name in archive.namelist() if Path(name).name == "congress_edges.dat"]
        graph = nx.parse_edgelist(archive.read(member).decode().splitlines(), nodetype=int, create_using=nx.DiGraph)
    if graph.number_of_nodes() != counts["members appearing in an edge"] or graph.number_of_edges() != counts["distinct directed pairs"]:
        raise RuntimeError("NetworkX and the independent graph counts disagree.")
    output.mkdir(parents=True)
    plain = "".join(f"{name}: {value}\n" for name, value in counts.items())
    targets, references = referencable_text.NumericReferenceableText(
        hypertarget_prefix="graph", text=plain
    ).get_formatted_text_and_references(HypertargetFormat(position=HypertargetPosition.WRAP))
    if [value.to_float() for value in references] != list(counts.values()):
        raise ValueError("The original target parser did not mark all observed counts.")

    class SourceReview(CheckReferencedNumericReviewBackgroundProductsConverser):
        product_fields_from_which_response_is_extracted = ("graph_counts",)

        def _get_text_from_which_response_should_be_extracted(self):
            return targets

        def _raise_self_response_error(self, **kwargs):
            raise ValueError(kwargs["title"])

    upstream_review = SourceReview(app=None, human_review=False, actions_and_conversations=ActionsAndConversations())
    member, edge = references[:2]
    expected_targets = dict(zip(counts, references))
    normal = [ReferencedValue(ref.value, ref.label, is_target=False) for ref in references]
    claims = {
        "exact": "\n".join(f"{key}: {link}" for key, link in zip(counts, normal)),
        "wrong_value": f"edge records: {ReferencedValue(str(int(edge.value) - 1), edge.label, is_target=False)}",
        "missing_target": f"member records: {ReferencedValue(member.value, 'absentcount', is_target=False)}",
        "wrong_sign": f"edge records: {ReferencedValue('-' + edge.value, edge.label, is_target=False)}",
        "wrong_quantity": f"distinct directed pairs: {normal[1]}",
    }

    def exact_counts(paper):
        used = set()
        for line in paper.splitlines():
            name, separator, body = line.partition(": ")
            if not separator or name in used or name not in expected_targets:
                return False
            used.add(name)
            links = find_hyperlinks(body)
            target = expected_targets[name]
            if (len(links) != 1 or find_numeric_values(body) or links[0].label != target.label
                    or links[0].to_float() != target.to_float()):
                return False
        return bool(used)

    checks = {}
    trace = ActionsAndConversations()
    manager = ConversationManager(actions_and_conversations=trace, should_print=False, conversation_name="social-source-review")
    manager.create_conversation()
    manager.append_user_message(targets)
    for key, paper in claims.items():
        try:
            upstream_review._check_extracted_numbers(paper)
            upstream = "accepted"
        except ValueError as err:
            if str(err) != "# Wrong numeric referencing":
                raise
            upstream = "rejected"
        checks[key] = {"upstream": upstream, "exact_count": "accepted" if exact_counts(paper) else "rejected"}
        manager.append_user_message(paper)
        manager.append_surrogate_message(json.dumps(checks[key], sort_keys=True))
    expected = {"exact": {"upstream": "accepted", "exact_count": "accepted"},
                "wrong_value": {"upstream": "rejected", "exact_count": "rejected"},
                "missing_target": {"upstream": "rejected", "exact_count": "rejected"},
                "wrong_sign": {"upstream": "accepted", "exact_count": "rejected"},
                "wrong_quantity": {"upstream": "accepted", "exact_count": "rejected"}}
    if checks != expected:
        raise RuntimeError(f"The original validator or count policy outcome changed: {checks}")
    journal = output / "local-actions.pkl"
    trace.actions.save_actions_to_file(journal)
    # Replay only the journal just created by the pinned library in this run.
    native = replay.replay_actions(journal, is_color=False)

    def messages(actions):
        return [item.content for item in actions[0].conversations.get_conversation(manager.conversation_name)]

    original_messages = [item.content for item in manager.conversation]
    native_messages = messages(native)
    # Keep the original action types and content, but replay against an empty
    # conversation store instead of the live conversation embedded by pickle.
    empty = Conversations()
    clean = Actions()
    clean.extend(replace(action, conversations=empty) for action in trace.actions)
    clean_journal = output / "clean-actions.pkl"
    clean.save_actions_to_file(clean_journal)
    replayed = replay.replay_actions(clean_journal, is_color=False)
    replayed_messages = messages(replayed)
    if replayed_messages != original_messages:
        raise RuntimeError("A fresh replay did not restore the exact recorded conversation.")
    (output / "source-targets.tex").write_text(targets, encoding="utf-8")
    (output / "report-links.tex").write_text(claims["exact"] + "\n", encoding="utf-8")
    report = {"upstream_commit": COMMIT, "versions": {"data-to-paper": version("data-to-paper"), "networkx": version("networkx")},
              "inputs": INPUTS, "counts": counts, "targets": {ref.label: ref.value for ref in references},
              "checks": checks, "conversation_messages": len(replayed_messages), "replay_actions": len(replayed),
              "native_replay": {"messages": len(native_messages), "exact": native_messages == original_messages}}
    (output / "trace-summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(execute(args.inputs, args.output), ensure_ascii=False, indent=2))
