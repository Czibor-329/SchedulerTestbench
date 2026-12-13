"""生产 Cycle 单进单出两序列比较：范围、原模板保障及依赖表真实复用。"""
from copy import deepcopy
import json
import pytest

from src.strategy import scheduler
from src.strategy import sequences
from src.planning.topology import LOCK_MODE_SHARED
from tests.support.events import replay_move_list
from src.strategy.batch import DedicatedServiceMachine
from tests.support import cycle_builders as builders


@pytest.fixture
def dedicated_search_configuration(tmp_path,monkeypatch):
    """隔离当前用户配置和模板库，显式开启两片压力批及两序列优化。"""
    path = tmp_path/'cycle.json'
    path.write_text(json.dumps(dict(dedicatedSequenceSearch=True,
        moveTemplateTable=False,cleanHandoffLoadLockOverlap=True,cleaningServiceUnloadRefill=True)),encoding='utf-8')
    monkeypatch.setenv('CT_CYCLE_CONFIG',str(path))
    monkeypatch.setenv('CT_CYCLE_TEMPLATE_DIR',str(tmp_path/'templates'))
    return path


def authorized_dedicated_problem(count=8, **options):
    """构造单手大气、双手真空及两个明确授权槽位的独立单进单出设备。"""
    problem = builders.dedicated_cycle_problem(count,loadlock_capacity=2,
        process_candidates=(('PM1','PM2','PM3'),), **options)
    for wafer in problem.wafers:
        for stage in wafer.stages:
            if stage.stage_type=='loadlock':
                stage.slot_options_by_chamber={stage.chamber:(1,2)}
    return problem


@pytest.mark.parametrize('family', sequences.FAMILIES)
@pytest.mark.parametrize('count', [6, 7])
def test_sequence_pressure_pairs_cross_pjob_boundary(dedicated_search_configuration, family, count):
    """奇数 PJob 尾片与下一 PJob 首片共压，单片只允许出现在总尾批。"""
    problem = authorized_dedicated_problem(count, pjob_names=['J1'] * 3 + ['J2'] * (count - 3),
        include_aligner=True, pre_clean_seconds=12)
    machine = DedicatedServiceMachine(problem)
    moves, _ = sequences.rollout_family(machine, family, 'LA')
    evidence = replay_move_list(problem, moves)
    expected = [frozenset(wafer.mat_id for wafer in problem.wafers[index:index + 2])
        for index in range(0, count, 2)]
    for lock in ('LA', 'LB'):
        actual = [frozenset(event.occupied_material_ids) for event in evidence.pressures_at_station(lock)
            if event.occupied_material_ids]
        assert actual == expected


@pytest.mark.parametrize('family', sequences.FAMILIES)
@pytest.mark.parametrize('completion_barrier', [False, True])
def test_product_tail_pairs_with_next_job_dummy_unless_completion_is_required(
        dedicated_search_configuration, family, completion_barrier):
    """尾产品与下一任务 Dummy 共压；显式完工前驱仍须先放行尾片防止等待环。"""
    problem = authorized_dedicated_problem(6, pjob_names=['J1'] * 3 + ['J2'] * 3)
    for index, wafer in enumerate(problem.wafers):
        wafer.cjob_id = 'CJ1' if index < 3 else 'CJ2'
    dummy = deepcopy(problem.wafers[-1])
    dummy.wid = dummy.mat_id = 100_000
    dummy.pjob_name = 'DummyJ2'
    dummy.route_name = 'DummyRouteJ2'
    dummy.dispatch_after = ('CJ1',) if completion_barrier else ()
    for stage in dummy.stages:
        if stage.stage_type == 'process':
            stage.dummy_owner = 'J2'
            stage.chamber, stage.cands = 'PM1', ['PM1']
        if stage.stage_type in ('source', 'sink'):
            stage.chamber, stage.slot = 'DummyPort', 0
    port = deepcopy(problem.chambers['LP1'])
    port.name, port.station_type, port.capacity = 'DummyPort', 'DummyPort', 1
    problem.chambers['DummyPort'] = port
    atmosphere = problem.robots['ATR']
    atmosphere.scope.append('DummyPort')
    atmosphere.pick_time['DummyPort'] = atmosphere.pick_time['LP1']
    atmosphere.place_time['DummyPort'] = atmosphere.place_time['LP1']
    problem.wafers.append(dummy)
    machine = DedicatedServiceMachine(problem)
    moves, _ = sequences.rollout_family(machine, family, 'LA')
    evidence = replay_move_list(problem, moves)
    products = {wafer.mat_id for wafer in problem.wafers[:-1]}
    expected_prefix = [frozenset(wafer.mat_id for wafer in problem.wafers[:2]),
        frozenset([problem.wafers[2].mat_id] + ([] if completion_barrier else [dummy.mat_id]))]
    pjobs = {wafer.mat_id: wafer.pjob_name for wafer in problem.wafers[:-1]}
    for lock in ('LA', 'LB'):
        actual = [frozenset(event.occupied_material_ids) for event in evidence.pressures_at_station(lock)
            if products.intersection(event.occupied_material_ids)]
        if lock == 'LA' or completion_barrier:
            assert actual[:2] == expected_prefix
        if completion_barrier:
            assert all(len({pjobs[material] for material in members if material in products}) == 1
                for members in actual)


def test_cycle_entry_compares_two_sequences_and_keeps_shorter_valid_result(dedicated_search_configuration):
    """实际 cycle 入口记录两个候选，最终工期不劣于同次已校验原模板。"""
    problem = authorized_dedicated_problem()
    result = scheduler.start_schedule_by_cycle(problem)
    diagnostics = result.cycle_diagnostics
    assert diagnostics['dedicatedSequenceSearchEnabled']
    assert diagnostics['dedicatedSequenceCandidateCount']==2
    assert {row['family'] for row in diagnostics['dedicatedSequenceCandidates']}==set(sequences.FAMILIES)
    assert result.makespan<=diagnostics['dedicatedSequenceOriginalMakespan']
    evidence = replay_move_list(problem, result.machine_moves)
    for index, wafer in enumerate(problem.wafers):
        assert [event.station for event in evidence.transfers
            if event.placed_material == wafer.mat_id and event.station.startswith('PM')] == [
                ('PM1', 'PM2', 'PM3')[index % 3]]


@pytest.mark.parametrize('family', sequences.FAMILIES)
@pytest.mark.parametrize('visits,reuse,dummy_wac', [(1, False, False), (2, False, False),
    (2, True, False), (2, False, True)])
def test_dummy_feed_rotates_and_shares_product_pressure_batch(dedicated_search_configuration, family, visits, reuse, dummy_wac):
    """编号分腔的 Dummy 仍逐轮发片；奇数前缀尾片与所属产品共压，不排空隔离。"""
    problem = builders.dedicated_dummy_problem(visits_per_chamber=visits, reuse_inventory=reuse, dummy_wac=dummy_wac)
    machine = DedicatedServiceMachine(problem)
    moves, _ = sequences.rollout_family(machine, family, 'LA')
    evidence = replay_move_list(problem, moves)
    dummy_chambers = {wafer.mat_id: next(stage.chamber for stage in wafer.stages
        if stage.stage_type == 'process') for wafer in problem.wafers if wafer.mat_id >= 100_000}
    feeds = [event.picked_material for event in evidence.transfers_by_robot('VTR')
             if event.station == 'LA']
    assert [dummy_chambers[material] for material in feeds if material in dummy_chambers] == [
        'PM1', 'PM2', 'PM3'] * visits
    placements = [event.station for event in evidence.transfers_by_robot('VTR')
                  if event.placed_material in dummy_chambers and event.station.startswith('PM')]
    assert placements == ['PM1', 'PM2', 'PM3'] * visits
    if family == sequences.BACKWARD:
        assert [(event.station, event.operation) for event in evidence.transfers_by_robot('VTR')[:2]] == [
            ('LA', 'pick'), ('LA', 'pick')]
    if visits == 1:
        batches = [set(event.occupied_material_ids) for event in evidence.pressures_at_station('LA')]
        assert {100_002, problem.wafers[0].mat_id} in batches


@pytest.mark.parametrize('dummy_wac', [False, True])
def test_backward_parallel_batches_follow_complete_unload_refill_rows(dedicated_search_configuration, dummy_wac):
    """手写九行 Dummy/产品交接：整批两片出 PM 到出口后才取下一批，两腔均守屏障。"""
    from src.planning.topology import analyze_cycle_topology, apply_cycle_chamber_assignments
    problem = builders.dedicated_dummy_problem(dummy_wac=dummy_wac)
    apply_cycle_chamber_assignments(problem, analyze_cycle_topology(problem))
    moves, _ = sequences.rollout_family(DedicatedServiceMachine(problem),
        sequences.BACKWARD, 'LA')
    events = replay_move_list(problem, moves).transfers_by_robot('VTR')
    products = [wafer.mat_id for wafer in problem.wafers[:6]]
    pairs = [(100_000, 100_002), (100_004, 100_001), (100_003, 100_005),
             tuple(products[:2]), tuple(products[2:4]), tuple(products[4:6])]
    expected = []
    for first, second in pairs:
        expected.extend([('LA', 'pick', first), ('LA', 'pick', second),
            ('PM', 'place', first), ('PM', 'place', second),
            ('PM', 'pick', first), ('PM', 'pick', second),
            ('LB', 'place', first), ('LB', 'place', second)])
    actual = [('PM' if event.station.startswith('PM') else event.station, event.operation,
               event.picked_material if event.operation == 'pick' else event.placed_material) for event in events]
    assert actual == expected
def test_parallel_dummy_wac_selects_only_the_two_explicit_families(dedicated_search_configuration):
    """旧逐片 DummyWAC 宏模板只作工期对照，不能代替被搜索的两种完整序列。"""
    problem = builders.dedicated_dummy_problem(dummy_wac=True)
    result = scheduler.start_schedule_by_cycle(problem)
    assert not result.cycle_diagnostics['dedicatedSequenceOriginalSelectable']
    assert result.cycle_diagnostics['dedicatedSequenceSelectedFamily'] in sequences.FAMILIES
    candidates = result.cycle_diagnostics['dedicatedSequenceCandidates']
    assert all(candidate['status'] == 'passed' for candidate in candidates)
    best = min(candidates, key=lambda candidate: candidate['makespan'])
    assert result.cycle_diagnostics['dedicatedSequenceSelectedFamily'] == best['family']
    assert result.makespan == best['makespan']
def test_backward_entry_pair_shares_door_and_keeps_alignment(dedicated_search_configuration):
    """同锁双取只有一次开关门，中间仍显式输出同站 PreTrans。"""
    problem = authorized_dedicated_problem()
    # 与生产入口一致，先继承原模板的逐片目标，才能判断双取后的落腔承诺。
    from src.planning.topology import analyze_cycle_topology, apply_cycle_chamber_assignments
    apply_cycle_chamber_assignments(problem, analyze_cycle_topology(problem))
    moves, _ = sequences.rollout_family(DedicatedServiceMachine(problem),
        sequences.BACKWARD, 'LA')
    picks = sorted([move for move in moves if move['MoveType'] == 0
        and move.get('SrcStationList') == ['LA']], key=lambda move: move['StartTime'])
    first, second = picks[:2]
    between = [move for move in moves if move['StartTime'] >= first['EndTime']
        and move['EndTime'] <= second['StartTime']]
    assert any(move['MoveType'] == 5 and move.get('SrcStationList') == ['LA']
        and move.get('DestStationList') == ['LA'] for move in between)
    assert not any(move['MoveType'] in (6, 7) and move.get('Station') == 'LA' for move in between)
def test_backward_delivers_old_wafer_before_picking_replacement(dedicated_search_configuration):
    """目标腔仍有旧片时，backward 不能先取生片；旧片必须先真实放进出口锁。"""
    from src.planning.topology import analyze_cycle_topology, apply_cycle_chamber_assignments
    problem = authorized_dedicated_problem(8, process_seconds=[300])
    apply_cycle_chamber_assignments(problem, analyze_cycle_topology(problem))
    moves, _ = sequences.rollout_family(DedicatedServiceMachine(problem),
        sequences.BACKWARD, 'LA')
    events = replay_move_list(problem, moves).transfers_by_robot('VTR')
    targets = {wafer.mat_id: wafer.cycle_parallel_chamber for wafer in problem.wafers}
    last_in_chamber, delivered = {}, set()
    replacements = 0
    for event in events:
        if event.station == 'LB' and event.placed_material is not None:
            delivered.add(event.placed_material)
        elif event.station.startswith('PM') and event.placed_material is not None:
            last_in_chamber[event.station] = event.placed_material
        elif event.station == 'LA' and event.picked_material is not None:
            old = last_in_chamber.get(targets[event.picked_material])
            if old is not None:
                assert old in delivered
                replacements += 1
    assert replacements >= 3
    assert not any(event.operation == 'swap' for event in events)
def test_failed_candidates_keep_original_cycle(dedicated_search_configuration,monkeypatch):
    """两族失败不得把原来可执行的 Cycle 变成失败，也不得调用其它策略。"""
    problem = authorized_dedicated_problem()
    original = scheduler._schedule_original_cycle(deepcopy(problem))
    def reject(machine,**kwargs):
        """制造受控候选失败，覆盖实际生产选择边界。"""
        raise sequences.FamilySearchInfeasibleError([
            dict(family=family,status='infeasible',error='controlled') for family in sequences.FAMILIES])
    monkeypatch.setattr(sequences,'search_family_schedule',reject)
    result = scheduler.start_schedule_by_cycle(problem)
    assert result.machine_moves==original.machine_moves
    assert result.cycle_diagnostics['dedicatedSequenceDecision']=='all-candidates-rejected'
    assert result.cycle_diagnostics['dedicatedSequenceSelectedFamily']=='original-cycle'


def test_original_phase_rejection_can_use_valid_sequence(dedicated_search_configuration):
    """原模板无法恢复其固定相位时，合法候选仍可从实际物理快照接续。"""
    problem = authorized_dedicated_problem()
    def reject_original(*args,**kwargs):
        """模拟已知的原模板适用性拒绝，不把它当成候选也必然失败。"""
        raise ValueError('original-phase-rejected')
    result = sequences.choose_dedicated_schedule(problem,
        sequences.dedicated_search_scope(problem),reject_original)
    assert result.cycle_diagnostics['dedicatedSequenceOriginalMakespan'] is None
    assert result.cycle_diagnostics['dedicatedSequenceDecision']=='selected'
def test_template_hit_skips_comparison_and_flag_change_invalidates_cache(dedicated_search_configuration,monkeypatch):
    """依赖表命中跳过所有候选，热关闭优化不得复用开启时的计划。"""
    path = dedicated_search_configuration
    values = json.loads(path.read_text())
    values['moveTemplateTable']=True
    path.write_text(json.dumps(values),encoding='utf-8')
    problem = authorized_dedicated_problem()
    def reject_original(*args,**kwargs):
        """确保本用例实际覆盖无旧宏计划的两序列族结果入表。"""
        raise ValueError('original-unavailable-for-cache-test')
    with monkeypatch.context() as context:
        context.setattr(scheduler,'_schedule_original_cycle',reject_original)
        first = scheduler.start_schedule_by_cycle(deepcopy(problem))
    assert first.cycle_plan is None
    assert first.cycle_diagnostics['moveTemplateWriteStatus']=='stored'
    def forbidden(*args,**kwargs):
        """命中后再次推演即失败。"""
        pytest.fail('缓存命中仍运行两族比较')
    with monkeypatch.context() as context:
        context.setattr(sequences,'choose_dedicated_schedule',forbidden)
        second = scheduler.start_schedule_by_cycle(deepcopy(problem))
    assert second.machine_moves==first.machine_moves
    assert second.cycle_diagnostics['moveTemplateStatus']=='hit'
    assert second.cycle_diagnostics['dedicatedSequenceCandidateCount']==0
    values['dedicatedSequenceSearch']=False
    path.write_text(json.dumps(values),encoding='utf-8')
    third = scheduler.start_schedule_by_cycle(deepcopy(problem))
    assert third.cycle_diagnostics['moveTemplateStatus']=='miss'
    assert 'dedicatedSequenceDecision' not in third.cycle_diagnostics


def test_shared_locks_do_not_enter_search(dedicated_search_configuration,monkeypatch):
    """共享进出锁仍按已有 Cycle 执行，不创建单进单出候选。"""
    def forbidden(*args,**kwargs):
        """范围外调用搜索即失败。"""
        pytest.fail('共享锁误入两序列优化')
    monkeypatch.setattr(sequences,'choose_dedicated_schedule',forbidden)
    result = scheduler.start_schedule_by_cycle(builders.parallel_problem(6))
    assert result.cycle_diagnostics['loadLockMode']==LOCK_MODE_SHARED
    assert result.cycle_diagnostics['loadLockBatchSize']==1
    assert all(len(move.get('MatIDList') or [])<=1 for move in result.machine_moves if move['MoveType']==10)
    assert 'dedicatedSequenceDecision' not in result.cycle_diagnostics
