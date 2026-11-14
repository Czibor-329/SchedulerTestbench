"""验证单腔 PJob 隔离与双腔全局 WAC 待办的边界。"""

from copy import deepcopy
import pytest

from app.backend.validation.move_validation import (
    MachineState,
    MaterialState,
    MoveStateReplay,
    SlotPhase,
    SlotState,
    validate_move_list,
    DoorState,
)
from app.backend.validation.move_replay import validate_move_plan
from tests.support.move_validation_fixtures import move


def _dual_chamber_wac_update() -> dict:
    """构造两个 PJob 共用双腔全局 WAC 周期的最小快照。"""
    return {
        "Stations": {"PM1": {
            "Type": "MultiProcessChamber",
            "Capacity": 2,
            "StateVariables": {"ProcessCount": {"Value": {"Value": 2}}},
        }},
        "Robots": {},
        "Materials": [],
        "ProcessJobs": [
            {
                "JobName": pjob_name,
                "OriginRoute": {"RouteSteps": [{
                    "StepID": 4,
                    "Visits": [{
                        "StationName": "PM1",
                        "ProcessRecipe": "ProductRecipe",
                        "AfterOutPM": [{
                            "CheckConditions": {"WAC": [{
                                "TaskName": "WacClean",
                                "UpdateStateVariables": ["ProcessCount"],
                            }]},
                            "ExecuteOrder": [{
                                "StateVariableName": "ProcessCount",
                                "ThresholdValueList": [2, 9999],
                            }],
                        }],
                    }],
                }]},
            }
            for pjob_name in ("P1", "P2")
        ],
    }


def test_dual_chamber_wac_clears_pending_obligation_across_pjobs() -> None:
    """双腔全局 WAC 完成后不得残留另一个 PJob 的同腔室待办。"""
    state = MachineState.from_sources(None, _dual_chamber_wac_update())
    state.pending_wac_obligations.add(("PM1", "P1", "ProcessCount", "WacClean"))
    clean_move = move(
        1, 9, 0, 10,
        ModuleName="PM1", MatIDList=[], StepIDList=[], SlotList=[1, 2],
        PJobName=["P2"], CleanTaskName="WacClean",
        IsLastCleanTaskMove=True,
    )
    replay = MoveStateReplay(None, [clean_move], state)
    replay.update_move_state({"MoveID": 1, "MoveState": MoveStateReplay.RUNNING})
    replay.update_move_state({"MoveID": 1, "MoveState": MoveStateReplay.DONE})

    assert replay.state.pending_wac_obligations == set()
    assert replay.state.wac_counter_value(
        replay.state.stations["PM1"], "P1", "ProcessCount",
    ) == 0

    replay.state.stations["PM1"].slots[1] = SlotState(
        phase=SlotPhase.UNPROCESSED,
        material=MaterialState(102, pjob_name="P1", step_id=4),
    )
    assert validate_move_list(
        None,
        [move(
            2, 9, 11, 21,
            ModuleName="PM1", MatIDList=[102], StepIDList=[4], SlotList=[1],
            PJobName=["P1"], ProcessRecipe="ProductRecipe",
        )],
        replay.state,
    ) == []


@pytest.mark.parametrize('dual', [False, True], ids=['single-pjob', 'dual-logical-cycle'])
def test_omitted_zero_process_accounts_once_and_keeps_wac_due(dual):
    """零秒关门补齐须累计配方权重；单腔隔离 PJob，双槽按一次同步工艺计数。"""
    payload = _dual_chamber_wac_update()
    payload['Stations']['PM1'].update(Type='MultiProcessChamber' if dual else 'ProcessChamber',
        Capacity=2 if dual else 1, StateVariables={})
    payload['ProcessRecipes'] = [dict(ModuleName='PM1', Name='ProductRecipe', Time=0,
                                      Weight={'ProcessCount': 1, 'Dose': 3})]
    for job in payload['ProcessJobs']:
        job['OriginRoute']['RouteSteps'][0]['NeedProcess'] = True
        job['MatList'] = [101, 102] if job['JobName'] == 'P1' else [201, 202]
    state = MachineState.from_sources(None, payload)
    for index, pjob in enumerate(('P1', 'P2', 'P1')):
        station = state.stations['PM1']
        station.door = DoorState.OPEN
        first_id = 101 if pjob == 'P1' else 201
        for slot in range(1, 3 if dual else 2):
            station.slots[slot] = SlotState(SlotPhase.UNPROCESSED, MaterialState(first_id + slot - 1, pjob, 4))
        # 双腔共享周期在第二次访问就到期；第三次必须阻止，不能按 PJob 豁免。
        checked = validate_move_plan(None, [move(index + 1, 7, index, index, ModuleName='PM1')], state)
        if dual and index == 2:
            assert any('[MVL-CLEAN-WAC-MISSING]' in issue for issue in checked.issues)
            break
        assert checked.issues == []
        state = checked.completed_state
        station = state.stations['PM1']
        assert station.state_variables['Dose'] == 3 * (index + 1)
        assert state.wac_counter_value(station, pjob, 'ProcessCount') == (index + 1 if dual else (2 if index == 2 else 1))
        # 重复触发关门不会重复完成同一片或重复累计。
        repeated = validate_move_plan(None, [move(20 + index, 7, index, index, ModuleName='PM1')], state)
        assert repeated.issues == []
        assert repeated.completed_state.stations['PM1'].state_variables['Dose'] == station.state_variables['Dose']
    if not dual:
        assert state.wac_counter_value(state.stations['PM1'], 'P2', 'ProcessCount') == 1
        assert state.pending_wac_obligations == {('PM1', 'P1', 'ProcessCount', 'WacClean')}
        missing = deepcopy(state)
        missing.stations['PM1'].slots[1] = SlotState(SlotPhase.UNPROCESSED, MaterialState(101, 'P1', 4))
        assert any('[MVL-CLEAN-WAC-MISSING]' in issue for issue in validate_move_list(None,
            [move(30, 7, 3, 3, ModuleName='PM1')], missing))
    station = state.stations['PM1']
    station.slots = {slot: SlotState() for slot in station.slots}
    station.door = DoorState.CLOSED
    checked = validate_move_plan(None, [move(40, 9, 4, 4, ModuleName='PM1', MatIDList=[],
        SlotList=list(station.slots), PJobName=['P1'], CleanTaskName='WacClean', IsLastCleanTaskMove=True)], state)
    assert checked.issues == []
    assert checked.completed_state.wac_counter_value(checked.completed_state.stations['PM1'], 'P1', 'ProcessCount') == 0


@pytest.mark.parametrize("dual", [False, True], ids=["single", "dual"])
def test_explicit_zero_process_after_close_accounts_once(dual):
    """显式零秒工艺由自身记账，关门不能提前补齐；重复工艺仍拒绝。"""
    payload = _dual_chamber_wac_update()
    payload["Stations"]["PM1"].update(Type="MultiProcessChamber" if dual else "ProcessChamber",
                                      Capacity=2 if dual else 1, StateVariables={})
    payload["ProcessRecipes"] = [dict(ModuleName="PM1", Name="ProductRecipe", Time=0,
                                       Weight={"ProcessCount": 1})]
    for job in payload["ProcessJobs"]:
        job["OriginRoute"]["RouteSteps"][0]["NeedProcess"] = True
        job["MatList"] = [101, 102] if job["JobName"] == "P1" else [201, 202]
    state = MachineState.from_sources(None, payload)
    station = state.stations["PM1"]
    station.door = DoorState.OPEN
    slots = list(range(1, 3 if dual else 2))
    materials = [100 + slot for slot in slots]
    for slot, material in zip(slots, materials):
        station.slots[slot] = SlotState(SlotPhase.UNPROCESSED, MaterialState(material, "P1", 4))
    close = move(1, 7, 0, 0, ModuleName="PM1")
    process = move(2, 9, 0, 0, ModuleName="PM1", MatIDList=materials, SlotList=slots,
                   StepIDList=[4] * len(slots), PJobName=["P1"] * len(slots),
                   ProcessRecipe="ProductRecipe", PreMoveID=[1])
    checked = validate_move_plan(None, [close, process], state)
    assert checked.issues == []
    assert checked.completed_state.wac_counter_value(checked.completed_state.stations["PM1"], "P1", "ProcessCount") == 1
    duplicate = dict(process, MoveID=3, PreMoveID=[])
    assert any("[MVL-PROCESS-001]" in issue for issue in validate_move_list(None, [duplicate], checked.completed_state))


def test_omitted_zero_process_preserves_reentry_visit_and_refreshes_recipe():
    """同腔重入用实际 StepID 的配方及 WAC 任务；跨代更新配方不能沿用旧索引。"""
    payload = _dual_chamber_wac_update()
    payload['Stations']['PM1'].update(Type='ProcessChamber', Capacity=1, StateVariables={})
    payload['ProcessJobs'] = payload['ProcessJobs'][:1]
    job = payload['ProcessJobs'][0]
    job['MatList'] = [101]
    first = job['OriginRoute']['RouteSteps'][0]
    first['NeedProcess'] = True
    second = deepcopy(first)
    second['StepID'] = 6
    second['Visits'][0]['ProcessRecipe'] = 'SecondRecipe'
    rule = second['Visits'][0]['AfterOutPM'][0]
    rule['CheckConditions']['WAC'][0]['TaskName'] = 'SecondWacClean'
    rule['ExecuteOrder'][0]['ThresholdValueList'] = [1]
    job['OriginRoute']['RouteSteps'].append(second)
    payload['ProcessRecipes'] = [dict(ModuleName='PM1', Name=name, Time=0, Weight={'ProcessCount': 1})
                                  for name in ('ProductRecipe', 'SecondRecipe')]
    state = MachineState.from_sources(None, payload)
    state.stations['PM1'].slots[1] = SlotState(SlotPhase.UNPROCESSED, MaterialState(101, 'P1', 6))
    checked = validate_move_plan(None, [move(1, 7, 0, 0, ModuleName='PM1')], state)
    assert checked.issues == []
    assert checked.completed_state.pending_wac_obligations == {('PM1', 'P1', 'ProcessCount', 'SecondWacClean')}
    # 多个有权重的零秒重入工步无法由 PM 名判断，不能假装已经加工完成。
    state.stations['PM1'].slots[1].material.step_id = 5
    ambiguous = validate_move_plan(None, [move(2, 7, 0, 0, ModuleName='PM1')], state)
    assert ambiguous.issues == []
    assert ambiguous.completed_state.stations['PM1'].slots[1].phase is SlotPhase.UNPROCESSED
    refreshed = deepcopy(payload)
    refreshed['ProcessJobs'][0]['OriginRoute']['RouteSteps'][1]['Visits'][0]['ProcessRecipe'] = 'ProductRecipe'
    state.refresh_validation_metadata(refreshed)
    assert state.product_visit_recipes[('101', '6', 'PM1')] == 'ProductRecipe'
