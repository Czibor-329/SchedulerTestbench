"""周期 WAC 研究的计数闭合、独立清洁与免搜索实例化边界。

代数测试使用确定性 builder；平台验收复制真实设备到隔离目录，禁止写主数据。
"""
from copy import deepcopy
from fractions import Fraction
import json
import shutil

import pytest

from app.backend.theory_capacity.input_model import DeviceDurations
import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research.parametric_reference_schedules import ROUTES, DEVICE_PATH, read_timing
from prototypes.loadlock_research.periodic_wac_model import periodic_wac_model, affine_wac_edges
from prototypes.loadlock_research.periodic_wac_library import certify_wac, instantiate_wac
from prototypes.loadlock_research.parametric_certificates import certified_curve
from prototypes.loadlock_research.verification import replay_witness
from tests.support.capacity_problem_builders import cycle_problem


def test_wac_phase_cycles_preserve_materials_and_count_each_pm_independently():
    """不同路线的超周期必须逐腔整数次清洁，清洁边不得增加产品加工系数。"""
    for route in ROUTES.values():
        timing = DeviceDurations(cycle_problem(process_candidates=route, wafer_count=1))
        for policy in ('F', 'R', 'X', 'D'):
            names = [name for node in route for name in node]
            model, metadata = periodic_wac_model(timing, route, policy, 0,
                                                 phases={name: 1 + index % 2 for index, name in enumerate(names)})
            edges = affine_wac_edges(model)
            curve, _ = certified_curve(len(model.actions), edges)
            for stage in route:
                for name in stage:
                    assert sum(item['station'] == name for item in metadata['cleaning_after'].values()) == (
                        len(metadata['word']) // len(stage) // 2)
            for event in metadata['cleaning_after']:
                assert model.actions[event].kind == 'pick'
                assert all(edge.coefficient == 0 for edge in edges if edge.source == event)
            witness = dict(**metadata, graph=model.evidence(float(curve[0].line.value(0)) + 1e-6))
            assert replay_witness(witness, list(map(len, route)))['passed']


@pytest.mark.parametrize('phases', [{}, {'PM1': 0}, {'PM1': 3}, {'PM1': 1.5}])
def test_wac_rejects_missing_or_invalid_count_phase(phases):
    """计数边界错误必须在建图时拒绝，不能生成貌似已闭合的周期。"""
    timing = DeviceDurations(cycle_problem(process_candidates=[['PM1']], wafer_count=1))
    with pytest.raises(ValueError, match='相位'):
        periodic_wac_model(timing, ROUTES['single'], 'D', 0, phases=phases)


@pytest.mark.dataset
@pytest.mark.integration
def test_wac_standard_moves_enforce_count_and_query_without_solver(tmp_path, monkeypatch):
    """正式 WAC 规则参与回放；删清洁或删计数复位都必须拒绝下一次产品加工。"""
    if not DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备主数据后可运行 WAC 物理验收')
    copied = tmp_path / 'device.json'
    shutil.copyfile(DEVICE_PATH, copied)
    timing, _ = read_timing(copied)
    device = json.loads(copied.read_text(encoding='utf-8'))
    record = certify_wac(timing, device, ROUTES['mixed'], 'X', 'LA', {'PM1': 2, 'PM2': 1, 'PM3': 2})
    from prototypes.loadlock_research import parametric_certificates, physical_witness

    def reject_search(*args, **kwargs):
        """查询不得重新求周期或运行正环搜索。"""
        raise AssertionError('query must not optimize')

    monkeypatch.setattr(parametric_certificates, 'relax_constraints', reject_search)
    monkeypatch.setattr(parametric_certificates, 'separate_at_parameter', reject_search)
    witnesses = []
    for parameter in (Fraction(0), Fraction(35, 3), Fraction(1000)):
        witness = instantiate_wac(record, parameter)
        physical = physical_witness.validate_physical_witness(witness, device, timing, repetitions=2)
        assert physical['passed'], physical['issues']
        assert physical['wacCounters']['closed']
        cleanings = [move for move in physical['moves'] if move.get('CleanTaskName') == 'WacClean']
        assert cleanings and all(not move['MatIDList'] for move in cleanings)
        witnesses.append(witness)
    validate = physical_witness.validate_move_plan

    def remove_clean(task, moves, payload, **kwargs):
        """保留全部产品加工，故意删除独立清洁动作。"""
        return validate(task, [move for move in moves if not move.get('CleanTaskName')], payload, **kwargs)

    monkeypatch.setattr(physical_witness, 'validate_move_plan', remove_clean)
    rejected = physical_witness.validate_physical_witness(witnesses[1], device, timing, repetitions=2)
    assert any('[MVL-CLEAN-WAC-MISSING]' in issue for issue in rejected['issues'])

    def omit_reset(task, moves, payload, **kwargs):
        """清洁动作仍执行，但禁止复位计数，证明校验不是只检查清洁有无。"""
        initial = deepcopy(kwargs['initial_state'])
        initial.clean_task_state_variables.clear()
        return validate(task, moves, payload, initial_state=initial)

    monkeypatch.setattr(physical_witness, 'validate_move_plan', omit_reset)
    rejected = physical_witness.validate_physical_witness(witnesses[1], device, timing, repetitions=2)
    assert any('[MVL-CLEAN-WAC-MISSING]' in issue for issue in rejected['issues'])
