"""真空搬运上界的独立进度势函数、完整枚举和精确证书拒绝边界。"""

from copy import deepcopy
from fractions import Fraction

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.pjob_cycle_search.vacuum_transport_bounds import (
    ARTIFACT_TYPE, SCHEMA_VERSION, build_transport_graph, graph_fingerprint,
    solve_transport_bound, verify_certificate, verify_dual,
)
from tests.support.vacuum_transport_builders import vacuum_transport_input


def handling_only_certificate(graph, process_counts, handling_seconds=2):
    """用每片已经完成的取放次数独立推导证书，无需运行流量优化器。

    手持第 i 工序完成片贡献 2i+1 次，PM 中第 i 工序片贡献 2i 次。
    势函数取其负工时；每片归库恰好抵消 2(k+1) 次必要取放。
    """
    potentials = []
    for _, hands, chambers in graph.states:
        completed_actions = sum(2 * stage + 1 for _, stage in hands)
        completed_actions += sum(2 * token[1] for token in chambers if token is not None)
        potentials.append(-handling_seconds * completed_actions)
    prices = [handling_seconds * 2 * (count + 1) for count in process_counts]
    necessary = verify_dual(graph, prices, potentials)
    return dict(artifactType=ARTIFACT_TYPE, schemaVersion=SCHEMA_VERSION,
                graphSha256=graph_fingerprint(graph), stateCount=len(graph.states), edgeCount=len(graph.edges),
                streamShares=list(map(str, graph.stream_shares)), streamKinds=graph.stream_kinds,
                prices=list(map(str, prices)), potentials=list(map(str, potentials)),
                necessarySecondsPerProduct=str(necessary), exactUpperBoundWph=str(Fraction(3600) / necessary))


@pytest.mark.parametrize("process_stages,dummy_counts,expected", [
    pytest.param((("PM1",),), {}, Fraction(8), id="single-chamber"),
    pytest.param((("PM1",), ("PM1",), ("PM1",)), {}, Fraction(16), id="physical-chamber-reentry"),
    pytest.param((("PM1", "PM2"),), {"PM1": 2, "PM2": 2}, Fraction(232, 25), id="finite-job-dummy-trips"),
])
def test_exact_progress_certificate_covers_all_hand_and_chamber_states(process_stages, dummy_counts, expected):
    """独立手算覆盖单腔、重入和 Dummy；产品数只归一化必要清洁趟数。"""
    problem = vacuum_transport_input(process_stages=process_stages, dummy_counts=dummy_counts)
    graph = build_transport_graph(problem)
    counts = [len(process_stages), *([1] * len(dummy_counts))]
    certificate = handling_only_certificate(graph, counts)
    assert verify_certificate(graph, certificate) == expected
    assert max(len(state[1]) for state in graph.states) == 2
    assert all(len(state[2]) == len(problem.stations) - 4 for state in graph.states)
    assert graph.stream_kinds == ["product", *(["dummy"] * len(dummy_counts))]
    assert graph_fingerprint(graph) == graph_fingerprint(build_transport_graph(problem))


@pytest.mark.parametrize("damage", ["price", "potential", "missing-state", "edge-count", "future-version"])
def test_certificate_rejects_unproved_time_and_incomplete_graph(damage):
    """价格放宽、遗漏势函数或图变化均不能被当成全动作空间的上界证明。"""
    graph = build_transport_graph(vacuum_transport_input())
    certificate = deepcopy(handling_only_certificate(graph, [1]))
    if damage == "price":
        certificate["prices"][0] = "9"
    elif damage == "potential":
        certificate["potentials"][0] = "1000"
    elif damage == "missing-state":
        certificate["potentials"].pop()
    elif damage == "edge-count":
        certificate["edgeCount"] -= 1
    else:
        certificate["schemaVersion"] += 1
    with pytest.raises(ValueError, match="证书"):
        verify_certificate(graph, certificate)


def test_incomplete_enumeration_and_grouped_pick_are_not_certified():
    """状态预算不足不返回部分图；同臂双槽不能套用双臂逐片的必要动作数。"""
    problem = vacuum_transport_input()
    with pytest.raises(ValueError, match="状态预算"):
        build_transport_graph(problem, maximum_states=2)
    problem.robots["VTR"]["ArmInfo"] = {"ArmA": {"IsEnable": True, "SlotIDs": [1, 2]}}
    with pytest.raises(ValueError, match="逐片取放"):
        build_transport_graph(problem)


@pytest.mark.external_model
def test_discovery_can_be_rechecked_without_optimizer(monkeypatch):
    """可选 Gurobi 只发现证书；归档复核禁用发现函数并仍得到手算八秒下界。"""
    gurobi = pytest.importorskip("gurobipy", reason="安装并授权 Gurobi 后恢复流量发现测试")
    graph = build_transport_graph(vacuum_transport_input())
    try:
        certificate = solve_transport_bound(graph)
    except gurobi.GurobiError as error:
        if error.errno == gurobi.GRB.Error.NO_LICENSE:
            pytest.skip("有效 Gurobi 授权可用后恢复流量发现测试")
        raise

    def reject_discovery(*args, **kwargs):
        """免搜索复核不允许重新优化或重新发现势函数。"""
        raise AssertionError("unexpected optimizer")

    monkeypatch.setattr(gurobi, "Model", reject_discovery)
    assert verify_certificate(graph, certificate) == 8
    assert Fraction(certificate["upperBoundWph"]) >= Fraction(certificate["exactUpperBoundWph"])
    assert not certificate["periodicCandidateProved"] and not certificate["qualityCertified"]
