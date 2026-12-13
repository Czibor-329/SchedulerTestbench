"""把调度输出读成便于断言的事件；不做物理校验或序列审计。"""
from types import SimpleNamespace


class MoveEvents(SimpleNamespace):
    def transfers_by_robot(self, robot):
        return [event for event in self.transfers if event.robot == robot]

    def pressures_at_station(self, station):
        return [event for event in self.pressures if event.station == station]


def replay_move_list(problem, moves, initial_state=None):
    locations = {wafer.mat_id: (wafer.stages[0].chamber, wafer.stages[0].slot + 1)
                 for wafer in problem.wafers}
    hands = {}
    if initial_state is not None:
        for name, station in initial_state.stations.items():
            for slot_id, slot in station.slots.items():
                if slot.material is not None:
                    locations[slot.material.material_id] = (name, slot_id)
        for name, robot in initial_state.robots.items():
            for slot_id, material in robot.hands.items():
                if material is not None:
                    locations.pop(material.material_id, None)
                    hands[name, slot_id] = material.material_id
    result = MoveEvents(transfers=[], pressures=[], processes=[], cleans=[], final_locations=locations)
    for move in sorted(moves, key=lambda row: (row['StartTime'], row['MoveID'])):
        kind = move['MoveType']
        robot = move.get('Robot') or move.get('ModuleName')
        station = move.get('Station') or move.get('ModuleName')
        materials = move.get('MatIDList') or []
        common = dict(start_time=move['StartTime'], end_time=move['EndTime'])
        if kind in (0, 1, 2, 4):
            if kind == 4:
                station = move['StationList'][0]
                outgoing, incoming = move['RecvMatList'][0], move['SendMatList'][0]
                locations.pop(outgoing, None)
                locations[incoming] = (station, move['StnRecvSlotList'][0])
                hands[robot, move['SendSlotList'][0]] = None
                hands[robot, move['RecvSlotList'][0]] = outgoing
                rows = [('swap', outgoing, incoming, None, move['StnRecvSlotList'][0])]
            else:
                picking = kind in (0, 2)
                stations = move['SrcStationList' if picking else 'DestStationList']
                slots = move['SrcSlotList' if picking else 'DestSlotList']
                rows = []
                for index, material in enumerate(materials):
                    station = stations[min(index, len(stations) - 1)]
                    if picking:
                        locations.pop(material, None)
                        hands[robot, move['RobotSlotList'][index]] = material
                    else:
                        locations[material] = (station, slots[index])
                        hand = next(key for key, value in hands.items() if key[0] == robot and value == material)
                        hands[hand] = None
                    rows.append(('pick' if picking else 'place', material if picking else None,
                                 None if picking else material, slots[index] if picking else None,
                                 None if picking else slots[index]))
            for operation, picked, placed, picked_slot, placed_slot in rows:
                result.transfers.append(SimpleNamespace(
                    robot=robot, station=station, operation=operation,
                    picked_material=picked, placed_material=placed,
                    picked_slot=picked_slot, placed_slot=placed_slot,
                    held_materials_after=tuple(value for key, value in hands.items() if key[0] == robot and value is not None),
                    **common))
        elif kind == 10:
            occupied = tuple(material for material, (name, _) in locations.items() if name == station)
            result.pressures.append(SimpleNamespace(station=station, occupied_material_ids=occupied, **common))
        elif kind == 9:
            if materials:
                steps = move.get('StepIDList') or [move.get('StepID')] * len(materials)
                result.processes.extend(SimpleNamespace(station=station, material=material,
                                        step_id=steps[index], **common) for index, material in enumerate(materials))
            else:
                result.cleans.append(SimpleNamespace(station=station, task_name=move.get('CleanTaskName'),
                                     pjob_name=(move.get('PJobName') or [''])[0], **common))
    return result
