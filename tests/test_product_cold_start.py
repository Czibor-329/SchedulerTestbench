"""保存周期到完整冷启动输出的标准工步、锁策略、FIFO 和相位保持契约。"""
from copy import deepcopy
from fractions import Fraction
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import product_cold_start as cold
from app.backend.validation.move_validation import SWAP_MOVE
from prototypes.loadlock_research import search_dedicated_machine as machine_research
from prototypes.loadlock_research import parametric_certificates as certificates
from prototypes.loadlock_research.event_model import EventModel
from prototypes.loadlock_research.nonrecurrent_cleaning_library import product_cycle_model, certify_product_cycle
from prototypes.loadlock_research.exchange_action_model import adjacent_exchange_picks
from prototypes.loadlock_research.periodic_wac_library import instantiate_wac, read_curve
from prototypes.loadlock_research.parametric_cycles import active_segment
from prototypes.loadlock_research.finite_cleaning_boundaries import attach_finite_cleaning


@pytest.mark.dataset
@pytest.mark.integration
@pytest.mark.parametrize('route_name,policy', [
    pytest.param('single', 'F', id='single-fixed-return'),
    pytest.param('parallel', 'R', id='parallel-alternating-return'),
    pytest.param('serial', 'X', id='serial-cross-return'),
    pytest.param('mixed', 'D', id='mixed-dedicated-locks')])
def test_product_cold_start_preserves_routes_and_periods(tmp_path, monkeypatch, route_name, policy):
    """四条不同结构路线保存证书后免优化展开；零时间、单片和奇数排空均保留标准工步。"""
    if not cold.DEVICE_PATH.is_file():
        pytest.skip('恢复 PSEV300 设备及 R-096 路线后运行冷启动验收')
    copied = tmp_path / 'device.json'
    shutil.copyfile(cold.DEVICE_PATH, copied)
    timing, _ = cold.read_timing(copied)
    device = json.loads(copied.read_bytes())
    overview = machine_research.get_workspace_device_overview(machine_research.DEVICE_ID)
    snapshot = tmp_path / 'overview.json'
    snapshot.write_text(json.dumps(overview), encoding='utf-8')
    monkeypatch.setattr(machine_research, 'get_workspace_device_overview', lambda _: json.loads(snapshot.read_bytes()))
    model, metadata = product_cycle_model(timing, cold.ROUTES[route_name], policy, 'LA')
    sequence = metadata['vacuum_sequence']
    record = certify_product_cycle(model, metadata, list(map(len, cold.ROUTES[route_name])), device,
        timing, sequence, adjacent_exchange_picks(metadata, sequence))

    def reject(*args, **kwargs):
        """边界导出不得隐式调用搜索器或重新求相位。"""
        raise AssertionError('unexpected online optimization')

    for module, names in ((certificates, ('certified_curve','separate_at_parameter','relax_constraints')),
                          (EventModel, ('solve','offsets','evidence'))):
        for name in names:
            monkeypatch.setattr(module, name, reject)
    for parameter, count in [('0', 24), ('301/4', 24), ('1000', 1), ('1000', 25)]:
        seconds = active_segment(read_curve(record['periodCurve']), Fraction(parameter)).line.value(Fraction(parameter)) / record['productCount']
        query = dict(candidate='isolated-reference', process=parameter, secondsPerProduct=float(seconds),
            wph=float(3600 / seconds), witness=instantiate_wac(record, parameter))
        before = deepcopy(query)
        result = cold.export_cold_start(query, timing, route_name, policy, count)
        assert result['physical']['allProductsReturned'] and result['physical']['allProductStepsValidated']
        assert result['physical']['policyAndFifoValidated']
        assert result['searchCalls'] == 0 and not result['readyForDispatch']
        assert query == before
        if count >= 24:
            assert result['phaseEvidence']['savedPhasesPreserved']
        for move in result['MoveList']:
            if move['MoveType'] == SWAP_MOVE:
                assert move['MatIDList'] == move['RecvMatList'] + move['SendMatList']
                assert move['StepIDList'] == move['RecvMatStepIDList'] + move['SendMatStepIDList']
        for cleaning in ('PreClean', 'PostClean', 'DummyClean', 'DummyWAC'):
            cleaned = attach_finite_cleaning(result, cleaning, 0 if parameter == '0' else 110,
                dummy_visits=1 if parameter == '0' else 2, empty_seconds=0 if parameter == '0' else 20)
            assert cleaned['physical']['boundaryObligationsValidated']
            assert cleaned['secondsPerProduct'] == result['secondsPerProduct']
            if cleaning.startswith('Dummy'):
                trips = next(iter(cleaned['DummyReturnInfo'].values()))
                entries = [trip['RouteRecipe']['RouteSteps'][2]['Visits'][0]['StationName'] for trip in trips]
                exits = [trip['RouteRecipe']['RouteSteps'][6]['Visits'][0]['StationName'] for trip in trips]
                assert all((entry == exit_lock) == (policy in ('F', 'R')) for entry, exit_lock in zip(entries, exits))
                assert all((left == right) == (policy in ('F', 'D')) for left, right in zip(entries, entries[1:]))
                shift = cleaned['finiteCleaningBoundary']['prefixSeconds']
                assert cleaned['actionTrace'][0]['start'] == pytest.approx(result['actionTrace'][0]['start'] + shift)
        if count == 24:
            with pytest.raises(ValueError, match='策略'):
                cold.export_cold_start(query, timing, route_name, 'D' if policy != 'D' else 'F', count)
    assert json.loads(snapshot.read_bytes()) == overview
