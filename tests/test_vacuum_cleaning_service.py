"""WAC 研究查询边界：整数范围、有限候选域、完整证据、缓存隔离与 HTTP 错误。

使用合成参数，不读取或写入工作区设备；数学模型与物理回放由独立能力测试覆盖。
"""
from http import HTTPStatus
from unittest.mock import Mock

import pytest

from app.backend.api import http
from app.backend.theory_capacity.vacuum_cleaning_service import (
    _calculate_comparison, read_vacuum_cleaning_study,
)


@pytest.mark.parametrize("query", [
    {"threshold": ["0"]}, {"threshold": ["26"]}, {"processing": ["1.5"]},
    {"cleaning": [""]}, {"travel": ["-1"]}, {"handling": ["0"]},
    {"processing": ["1", "2"]}, {"mode": ["pre"]},
])
def test_query_rejects_ambiguous_or_unsupported_parameters(query):
    """不把非法范围、小数、重复值或未建模清洁静默当成默认 WAC。"""
    with pytest.raises(ValueError):
        read_vacuum_cleaning_study(query)


def test_comparison_preserves_evidence_and_does_not_leak_mutable_cache():
    """同一算例返回三腔数的真实证据，响应被修改不会破坏下一次读取。"""
    _calculate_comparison.cache_clear()
    query = {"processing": ["0"], "cleaning": ["100"], "threshold": ["1"]}
    result = read_vacuum_cleaning_study(query)
    assert [row["chambers"] for row in result["rows"]] == [1, 2, 3]
    two = result["rows"][1]
    assert two["best"]["secondsPerWafer"] == 57
    assert two["baseline"]["secondsPerWafer"] == 124
    for row in result["rows"]:
        assert row["enumeration"]["complete"]
        assert row["best"]["validation"]["valid"]
        assert row["baselineWph"] <= row["bestWph"] <= row["resourceUpperWph"] + 1e-8
        assert row["modelScope"]["coldStartReachabilityProved"] is False
        assert row["best"]["suppressedRefills"] == row["best"]["refillCount"]
    two["best"]["wph"] = -1
    repeated = read_vacuum_cleaning_study(query)
    assert repeated["rows"][1]["best"]["wph"] > 0
    assert _calculate_comparison.cache_info().hits == 1


def test_http_preserves_blank_input_and_reports_stable_error_code():
    """空输入不能经 parse_qs 丢失后回落到默认，HTTP 返回可判别的错误码。"""
    handler = object.__new__(http.ConfigEditorHandler)
    handler._send_json = Mock()
    handler.path = "/api/theory-capacity/vacuum-cleaning-study?threshold="
    handler.do_GET()
    payload, status = handler._send_json.call_args.args
    assert status == HTTPStatus.BAD_REQUEST
    assert payload["code"] == "VACUUM-CLEANING-INPUT"
    assert payload["ok"] is False
