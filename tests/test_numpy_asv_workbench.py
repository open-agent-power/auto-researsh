import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from register_numpy_asv_workbench import BENCHMARKS, evidence_notes, read_assessments


def comparison(old, new, marks, ratios=(1.0, 1.0), revision="verified source revision"):
    rows = [f"| {mark} | 1ms | 1ms | {ratio:.2f} | {name} |"
            for name, mark, ratio in zip(BENCHMARKS, marks, ratios, strict=True)]
    return "\n".join([f"Comparison: repeat-{old}-old -> repeat-{new}-new using {revision}", "", *rows, ""])


def timing_audit(arange, broadcast):
    return {"outcomes": {name: {"new_over_old_ratios_by_block_pair": ratios}
                         for name, ratios in zip(BENCHMARKS, (arange, broadcast), strict=True)}}


def test_asv_notes_keep_both_pair_assessments():
    raw = comparison(1, 2, ("+", "x"), revision="original ASV benchmark metadata")
    raw += comparison(1, 2, ("", ""), (0.9049, 0.9274)) + comparison(4, 3, ("+", "-"), (1.0263, 0.8931))
    audit = timing_audit((0.9049, 1.0263), (0.9274, 0.8931))
    assessments = read_assessments(raw.encode(), audit)
    assert assessments == {BENCHMARKS[0]: ["", "+"], BENCHMARKS[1]: ["", "-"]}
    notes, next_check = evidence_notes(audit, assessments)
    assert notes[:2] == ["time_arange_100 新旧比值 0.9049 / 1.0263", "time_broadcast 新旧比值 0.9274 / 0.8931"]
    assert "time_arange_100 未达变化判据 / 变慢" in notes[2]
    assert "time_broadcast 未达变化判据 / 改善" in notes[2]
    assert notes[-1] == next_check


def test_asv_legacy_windows_notes_are_identical():
    raw = comparison(1, 2, ("", ""), (1.1228, 1.0527)) + comparison(4, 3, ("", ""), (0.9814, 1.0962))
    audit = timing_audit((1.1228, 0.9814), (1.0527, 1.0962))
    assessments = read_assessments(raw.replace("\n", "\r\n").encode(), audit)
    notes, next_check = evidence_notes(audit, assessments)
    assert notes == [
        "time_arange_100 新旧比值 1.1228 / 0.9814",
        "time_broadcast 新旧比值 1.0527 / 1.0962",
        "ASV 默认比较未确认性能变化。用源码版本核对广播的比较身份，保留全部原样本。",
        "广播有两次同向偏慢。在另一台受控机器或不同输入规模上用相同源码和顺序复测，继续保留未确认状态。",
    ]
    assert next_check == notes[-1]


def test_asv_comparisons_require_two_complete_distinct_pairs():
    first = comparison(1, 2, ("", ""))
    second = comparison(4, 3, ("", "-"))
    for raw in (first + first, first + second.replace(BENCHMARKS[1], "unrelated")):
        with pytest.raises(ValueError, match="(?:comparison appears twice|must assess both pinned benchmarks)"):
            read_assessments(raw.encode(), timing_audit((1.0, 1.0), (1.0, 1.0)))


def test_asv_comparison_rejects_a_ratio_from_other_measurements():
    raw = comparison(1, 2, ("", "")) + comparison(4, 3, ("", "-"))
    with pytest.raises(ValueError, match="ratio differs from the timing data"):
        read_assessments(raw.encode(), timing_audit((1.0, 1.0), (1.0, 0.89)))
