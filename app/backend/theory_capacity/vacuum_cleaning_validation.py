"""周期研究的逐动作见证与独立回放：不使用差分图判断物理合法性。

输入为抽象零门服务词及定时势；输出两周期 Robot/Process/Clean 明细。
回放检查双手、单槽、完整加工、空腔清洁、WAC 阈值、FIFO 和周期同构。
计数在产品加工完成时增加、空腔清洁完成时清零，与平台可观察语义一致。
"""
from copy import deepcopy


TOLERANCE = 1e-7


def make_witness(parameters, word, state, period, offsets):
    """生成两周期动作和边界状态，负片号表示上一周期留下的产品。"""
    from .vacuum_cleaning_model import service_geometry

    period = float(period)
    offsets = list(map(float, offsets))
    queue, counts, pending = state
    input_ordinals, next_input = {}, 0
    for index, service in enumerate(word):
        if service["kind"] != "unload":
            input_ordinals[index] = next_input
            next_input += 1
    placements, unloads = {}, {}
    for index, service in enumerate(word):
        _, pick, place = service_geometry(parameters, service)
        if place is not None:
            placements[service["pm"]] = (index, offsets[index]+place+parameters.a)
        if service["due"]:
            unloads[service["pm"]] = offsets[index]+pick+parameters.a
    initial = []
    pending_pms = {pm for pm, _ in pending}
    for pm in range(parameters.m):
        record = {"wafer": None, "processReady": None, "count": counts[pm], "cleanUntil": None}
        if pm in queue:
            index, placed = placements[pm]
            record["wafer"] = input_ordinals[index]-next_input
            record["processReady"] = placed-period+parameters.p
            if record["processReady"] <= TOLERANCE:
                record["count"] += 1
        elif pm in pending_pms:
            end = unloads[pm]-period+parameters.C
            record["cleanUntil"] = end if end > TOLERANCE else None
            if end <= TOLERANCE:
                record["count"] = 0
        initial.append(record)
    # 服务词独立于动作手槽；按物料流选择确定的空手，跨服务保持 B 空手。
    occupancy = {pm: initial[pm]["wafer"] for pm in range(parameters.m)}
    actions, processes, cleans = [], [], []
    for cycle in range(2):
        for index, service in enumerate(word):
            start = cycle*period+offsets[index]
            pm, kind = service["pm"], service["kind"]
            station = f"PM{pm+1}"
            incoming = cycle*next_input+input_ordinals[index] if kind != "unload" else None
            outgoing = occupancy[pm] if kind != "refill" else None
            time = start
            if incoming is not None:
                actions.append({"kind": "pick", "station": "B", "hand": 0, "wafer": incoming, "start": time, "end": time+parameters.a})
                time += parameters.a
            actions.append({"kind": "travel", "source": "B", "station": station, "start": time, "end": time+parameters.d})
            time += parameters.d
            if outgoing is not None:
                hand = 1 if incoming is not None else 0
                actions.append({"kind": "pick", "station": station, "hand": hand, "wafer": outgoing, "start": time, "end": time+parameters.a})
                time += parameters.a
                occupancy[pm] = None
                if service["due"]:
                    cleans.append({"pm": pm, "start": time, "end": time+parameters.C})
                    if kind == "swap":
                        time += parameters.C
            if incoming is not None:
                actions.append({"kind": "place", "station": station, "hand": 0, "wafer": incoming, "start": time, "end": time+parameters.a})
                time += parameters.a
                processes.append({"pm": pm, "wafer": incoming, "start": time, "end": time+parameters.p})
                occupancy[pm] = incoming
            actions.append({"kind": "travel", "source": station, "station": "B", "start": time, "end": time+parameters.d})
            time += parameters.d
            if outgoing is not None:
                hand = 1 if incoming is not None else 0
                actions.append({"kind": "place", "station": "B", "hand": hand, "wafer": outgoing, "start": time, "end": time+parameters.a})
    return {"periodSeconds": period, "cycles": 2, "waferShift": next_input, "initial": initial, "actions": actions, "processes": processes, "cleans": cleans}


def validate_witness(parameters, witness):
    """独立事件回放两周期，返回稳定错误码和检查计数；不引用求解器约束。"""
    errors = []

    def require(condition, code):
        """积累结构化违约代码，允许一次回放报告多个风险。"""
        if not condition and code not in errors:
            errors.append(code)

    period = witness["periodSeconds"]
    chambers = deepcopy(witness["initial"])
    last_departure = [None]*parameters.m
    hands, location, busy_until = [None, None], "B", 0.0
    expected_input = 0
    expected_output = min((record["wafer"] for record in chambers if record["wafer"] is not None), default=0)
    initial_output = expected_output
    events = []
    # 同刻顺序：动作结束→加工结束→清洁开始→清洁结束→边界→下一动作开始。
    for action in witness["actions"]:
        # 零秒返 B 属于上一服务收尾；零秒离 B 属于下一服务开始。
        priority = 3.5 if action["kind"] == "travel" and action["station"] == "B" and action["end"] == action["start"] else 5
        events.append((action["start"], priority, "action_start", action))
        if action["kind"] != "travel" or action["end"] > action["start"]:
            events.append((action["end"], 0, "action_end", action))
    for process in witness["processes"]:
        require(abs(process["end"]-process["start"]-parameters.p) <= TOLERANCE, "PROCESS_DURATION")
        events.append((process["end"], 1, "process_end", process))
    for clean in witness["cleans"]:
        require(abs(clean["end"]-clean["start"]-parameters.C) <= TOLERANCE, "CLEAN_DURATION")
        events.append((clean["start"], 2, "clean_start", clean))
        events.append((clean["end"], 3, "clean_end", clean))
    for pm, record in enumerate(chambers):
        if record["processReady"] is not None and record["processReady"] > TOLERANCE:
            events.append((record["processReady"], 1, "process_end", {"pm": pm, "wafer": record["wafer"]}))
        if record["cleanUntil"] is not None:
            events.append((record["cleanUntil"], 3, "clean_end", {"pm": pm}))
    events.extend([(period, 4, "boundary", {"cycle": 1}), (2*period, 4, "boundary", {"cycle": 2})])
    boundaries, checked_actions = [], 0
    for time, _, event_kind, event in sorted(events, key=lambda value: value[:2]):
        if time > 2*period+TOLERANCE:
            continue
        if event_kind == "boundary":
            cycle = event["cycle"]
            require(location == "B" and hands == [None, None], "PERIOD_ROBOT_STATE")
            for pm, record in enumerate(chambers):
                original = witness["initial"][pm]
                expected_wafer = original["wafer"]+cycle*witness["waferShift"] if original["wafer"] is not None else None
                require(record["wafer"] == expected_wafer, "PERIOD_PM_MATERIAL")
                require(record["count"] == original["count"], "PERIOD_WAC_COUNT")
                for field in ("processReady", "cleanUntil"):
                    actual = max(0, record[field]-time) if record[field] is not None else 0
                    expected = max(0, original[field]) if original[field] is not None else 0
                    require(abs(actual-expected) <= TOLERANCE, "PERIOD_PM_TIMING")
            require(expected_input == cycle*witness["waferShift"], "PERIOD_INPUT_COUNT")
            require(expected_output == initial_output+cycle*witness["waferShift"], "PERIOD_OUTPUT_COUNT")
            boundaries.append(cycle)
            continue
        if event_kind in {"process_end", "clean_start", "clean_end"}:
            record = chambers[event["pm"]]
            if event_kind == "process_end":
                require(record["wafer"] == event["wafer"], "PROCESS_MATERIAL_MISSING")
                require(record["processReady"] is not None and abs(record["processReady"]-time) <= TOLERANCE, "PROCESS_TIMING")
                record["count"] += 1
                require(record["count"] <= parameters.K, "WAC_COUNT_OVERFLOW")
            elif event_kind == "clean_start":
                require(record["wafer"] is None, "CLEAN_NOT_EMPTY")
                require(record["count"] == parameters.K, "WAC_NOT_DUE")
                require(last_departure[event["pm"]] is not None and abs(last_departure[event["pm"]]-time) <= TOLERANCE, "WAC_NOT_IMMEDIATE")
                require(record["cleanUntil"] is None or record["cleanUntil"] <= time+TOLERANCE, "CLEAN_OVERLAP")
                record["cleanUntil"] = event["end"]
            else:
                require(record["wafer"] is None, "CLEAN_NOT_EMPTY")
                record["count"] = 0
                record["cleanUntil"] = None
            continue
        action = event
        kind, station = action["kind"], action["station"]
        record = None if station == "B" else chambers[int(station[2:])-1]
        if event_kind == "action_start":
            checked_actions += 1
            require(time >= busy_until-TOLERANCE, "ROBOT_OVERLAP")
            busy_until = action["end"]
            require(abs(action["end"]-time-(parameters.d if kind == "travel" else parameters.a)) <= TOLERANCE, "ACTION_DURATION")
            require(location == (action["source"] if kind == "travel" else station), "ROBOT_LOCATION")
            if kind == "travel":
                if action["end"] == time:
                    location = station
                continue
            hand, wafer = action["hand"], action["wafer"]
            require(hand in (0, 1), "ROBOT_HAND_INDEX")
            if kind == "pick":
                require(hands[hand] is None, "ROBOT_HAND_OCCUPIED")
                if record is not None:
                    require(record["wafer"] == wafer, "PM_PICK_MATERIAL")
                    require(record["processReady"] is not None and record["processReady"] <= time+TOLERANCE, "PROCESS_NOT_FINISHED")
            else:
                require(hands[hand] == wafer, "ROBOT_PLACE_MATERIAL")
                if record is not None:
                    require(record["wafer"] is None, "PM_SLOT_OCCUPIED")
                    require(record["cleanUntil"] is None or record["cleanUntil"] <= time+TOLERANCE, "CLEAN_NOT_FINISHED")
                    require(record["count"] < parameters.K, "WAC_MISSING")
        else:
            if kind == "travel":
                location = station
                continue
            hand, wafer = action["hand"], action["wafer"]
            if kind == "pick":
                hands[hand] = wafer
                if record is None:
                    require(wafer == expected_input, "INPUT_FIFO")
                    expected_input += 1
                else:
                    record["wafer"], record["processReady"] = None, None
                    last_departure[int(station[2:])-1] = time
            else:
                hands[hand] = None
                if record is None:
                    require(wafer == expected_output, "OUTPUT_FIFO")
                    expected_output += 1
                else:
                    record["wafer"], record["processReady"] = wafer, time+parameters.p
    return {"valid": not errors, "errorCodes": errors, "checkedActions": checked_actions, "checkedBoundaries": boundaries, "checks": ["two-hands", "single-pm-slot", "process-completion", "empty-clean", "clean-before-refill", "wac-process-count", "input-output-fifo", "periodic-state"]}
