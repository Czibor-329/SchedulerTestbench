"""标准 JSON 会话的首排、批量执行通知和新增物料重算。"""
from copy import deepcopy
import json

import pytest

from src import api
from src.runtime.session import RealtimeRescheduler
from tests.support.cycle_builders import single_node_problem


@pytest.fixture
def standard_input():
    problem = single_node_problem(2)
    topology = {'Stations': {}, 'Robots': {}}
    for name, chamber in problem.chambers.items():
        topology['Stations'][name] = {
            'Type': chamber.type, 'Capacity': max(chamber.capacity, 4) if name == 'LP1' else chamber.capacity,
            'PumpTime': chamber.pump_time, 'VentTime': chamber.vent_time,
            'PickPrepareTime': chamber.pick_prepare_time, 'PlacePrepareTime': chamber.place_prepare_time,
            'PickCompleteTime': chamber.pick_complete_time, 'PlaceCompleteTime': chamber.place_complete_time,
        }
    for name, robot in problem.robots.items():
        topology['Robots'][name] = {
            'Capacity': robot.capacity, 'ArmInfo': {'A': {'IsEnable': True, 'AccessibleStations': robot.scope}},
            'PickTime': robot.pick_time, 'PlaceTime': robot.place_time,
            'PrepTransTime': [{'SrcStation': source, 'DestStation': destination, 'TransType': kind, 'Time': 3.0}
                             for source in robot.scope for destination in robot.scope for kind in (0, 1)],
        }
    chain = [['LP1'], ['ATR'], ['LA', 'LB'], ['VTR'], ['PM1'], ['VTR'], ['LA', 'LB'], ['ATR'], ['LP1']]
    steps = [{'StepID': index, 'PostStepID': [index + 1] if index < 8 else [], 'NeedProcess': index == 4,
              'Visits': [{'StationName': name, **({'ProcessRecipe': 'Proc1'} if index == 4 else {})}
                         for name in stations]} for index, stations in enumerate(chain)]
    task = {
        'RequestID': 1,
        'Materials': [{'ID': index, 'SrcPortName': 'LP1', 'CurrentModuleName': 'LP1', 'SlotID': index,
                       'StepID': 0, 'PJobName': 'PJ1'} for index in (1, 2)],
        'ProcessJobs': [{'JobName': 'PJ1', 'Priority': 1, 'OriginRoute': {'Name': 'R'}, 'MatList': [1, 2]}],
        'ControlJobs': [{'TaskID': 'CJ1', 'JobType': 0, 'Priority': 1, 'TaskMode': 0,
                         'PJobNameList': ['PJ1'], 'MaterialCount': 2}],
        'Routes': {'R': {'RouteSteps': steps}},
        'ProcessRecipes': [{'Name': 'Proc1', 'ModuleName': 'PM1', 'Time': 30.0}],
    }
    return topology, task


def test_init_accepts_topology_without_validation():
    topology = {"Stations": {"invalid": {"Type": "unknown"}}}
    with api.session():
        api.init(json.dumps(topology))
        assert api._TOPOLOGY == topology


def test_session_creation_does_not_compile_or_schedule(monkeypatch):
    def unexpected_compile(*args, **kwargs):
        pytest.fail("创建会话不应编译或排程")

    monkeypatch.setattr("src.runtime.session.compile_problem", unexpected_compile)
    runtime = RealtimeRescheduler({})
    assert runtime.problem is None
    assert runtime._tracker is None


@pytest.mark.parametrize("use_api", [True, False])
def test_notifications_and_incremental_update(standard_input, use_api):
    topology, task = standard_input
    runtime = RealtimeRescheduler(topology)

    def schedule(payload):
        if use_api:
            return json.loads(api.update(json.dumps(payload)))
        runtime.start_schedule(payload)
        return runtime.standard_output()

    with api.session():
        api.init(json.dumps(topology))
        first = schedule(task)
        assert first['MoveList'] and first['Feedback'] == []
        notifications = [{'MoveID': move['MoveID'], 'MoveState': state, key: move[key]}
                         for move in first['MoveList'] for state, key in ((0, 'StartTime'), (1, 'EndTime'))]
        notifications.sort(key=lambda item: (item.get('StartTime', item.get('EndTime')), item['MoveID'], item['MoveState']))
        if use_api:
            api.updateMovestate(json.dumps({'RequestID': 1, 'BatchSeq': 1, 'Items': notifications}))
        following = deepcopy(task)
        if not use_api:
            following['MoveStates'] = notifications
        following['CurrentTime'] = max(move['EndTime'] for move in first['MoveList']) + 1
        following['Materials'].append({**task['Materials'][0], 'ID': 3, 'SlotID': 3})
        following['ProcessJobs'][0]['MatList'].append(3)
        following['ControlJobs'][0]['MaterialCount'] = 3
        second = schedule(following)
        assert second['Feedback'] == []
        assert min(move['MoveID'] for move in second['MoveList']) > max(move['MoveID'] for move in first['MoveList'])
        assert {material for move in second['MoveList'] for material in move.get('MatIDList', [])} == {3}
        assert any(move['MoveType'] == 1 and move.get('DestStationList') == ['LP1']
                   and move.get('DestSlotList') == [3] for move in second['MoveList'])


def test_snapshot_round_trip_preserves_module_and_slot_release_times():
    from src.machine.state import MachineState

    problem = single_node_problem(2)
    initial = {"Stations": {"PM1": {
        "TimeToAvailableOfSlot": {"0": 12, "1": 21},
        "StateExtensions": {"DoorBusyUntil": 7, "TransferBusyUntil": 15},
    }}}
    state = MachineState.from_sources(problem, initial)
    snapshot = state.to_update()
    pm = snapshot["Stations"]["PM1"]
    assert pm["TimeToAvailableOfSlot"] == {0: 15, 1: 21}
    extension = pm["StateExtensions"]
    assert [extension[key] for key in ("DoorBusyUntil", "TransferBusyUntil", "EnvironmentBusyUntil")] == [7, 15, 12]
    restored = MachineState.from_sources(problem, json.loads(json.dumps(snapshot)))
    assert restored.to_update() == snapshot


def test_batch_queues_notifications(standard_input):
    topology, task = standard_input
    with api.session():
        api.init(json.dumps(topology))
        plan = json.loads(api.update(json.dumps(task)))
        first = plan["MoveList"][0]
        start = {"MoveID": first["MoveID"], "MoveState": 0, "StartTime": first["StartTime"]}
        api.updateMovestate(json.dumps({"Items": [start]}))
        assert api._PENDING_MOVE_STATES == [start]


def test_late_completion_preserves_newer_door_reservation():
    from src.protocol import COMPLETE_MOVE
    from src.runtime.replay import MoveStateReplay

    def close(move_id, start, end):
        return {"MoveID": move_id, "MoveType": COMPLETE_MOVE, "Station": "PM1",
                "StartTime": start, "EndTime": end, "SlotList": [1]}

    replay = MoveStateReplay(single_node_problem(1), [close(1, 0, 5), close(2, 5, 10)])
    replay.update_move_state({"MoveID": 1, "MoveState": "Running"})
    replay.update_move_state({"MoveID": 2, "MoveState": "Running"})
    replay.update_move_state({"MoveID": 1, "MoveState": "Done", "EndTime": 7})
    station = replay.state.stations["PM1"]
    assert station.door_busy_until == 10
    assert replay.running_move_ids == {2}
    replay.update_move_state({"MoveID": 2, "MoveState": "Done", "EndTime": 12})
    assert station.door_busy_until == 12
    assert [move["EndTime"] for move in replay.executed_moves] == [7, 12]


def test_update_accepts_only_input_argument(standard_input, monkeypatch):
    topology, task = standard_input
    monkeypatch.setenv("CT_SCHEDULER_ALGORITHM", "other")
    task["Algorithm"] = "other"
    with api.session():
        api.init(json.dumps(topology))
        assert json.loads(api.update(json.dumps(task)))["MoveList"]
        with pytest.raises(TypeError):
            api.update(json.dumps(task), "cycle")
