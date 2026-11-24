"""Check the cover's projection of signed conditional study findings."""

from autoresearch.research_answer_report import _findings


def conditional_outcome(method, counts, **findings):
    return {"scope": "conditional_group_or_pearson", "action_ids": ["action-selected"],
            "findings": {"conditional_quality": {"column": "horsepower", "group_column": "model_year",
                         "observed_counts": counts, "selected_method_id": method, "action_id": "action-selected"},
                         **findings}}


def test_conditional_group_cover_reports_unassigned_rows_without_raw_labels():
    outcome = conditional_outcome("data.grouped-quality-profile", {"empty": 0, "declared_missing": 4},
                                  grouped_zeros={"horsepower": {"affected_groups": 0}})
    outcome["findings"]["conditional_quality"].update(
        concentration={"empty": {"total": 0, "affected_groups": 0}, "declared_missing": {
            "total": 3, "affected_groups": 2, "top_groups": [{"recorded_labels": ["example-label"]}]}},
        ungrouped_counts={"empty": 0, "declared_missing": 1})
    rows, _ = _findings({}, outcome)
    text = "\n".join(rows)
    assert "声明缺失 4 条" in text
    assert "按 model_year 执行了分组核查" in text
    assert "涉及 2 个已记录分组，另有 1 条缺少分组值" in text
    assert "example-label" not in text
    assert "零值出现在" not in text


def test_conditional_pearson_cover_reports_branch_and_preserves_undefined_result():
    outcome = conditional_outcome("data.numeric-association", {"zero": 0}, pearson={
        "target": "mpg", "overall": [{"predictor": "horsepower", "pearson_r": None,
                                     "reason": "constant_predictor", "n": 85, "excluded": 4}]})
    rows, _ = _findings({}, outcome)
    text = "\n".join(rows)
    assert "零值 0 条" in text
    assert "条件未触发，工作台执行了 Pearson 相关分析" in text
    assert text.count("样本 Pearson r") == 1
    assert "无法计算（比较字段在可用样本中为常量）" in text
