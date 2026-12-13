"""按选中的工单序列生成平台标准动作。"""
from .problem import MS, ticks


def order_moves(case, path):
    """从空机开始按工单顺序更新位置，资源时钟相互独立。"""
    moves = []
    positions = list(case.initial)
    hands = [{}, {}]
    slots = {s:{} for s in case.pm_names+case.locks}
    sides = {s:"ATR" for s in case.locks}
    steps = [0]*case.n
    clocks = [0]*len(case.resources)
    processes = {}

    def emit(kind, module, start, duration, members=(), **fields):
        """保留标准物料归属和路由步骤号，完毕后返回毫秒时刻。"""
        row = dict(MoveType=kind, ModuleName=module, RequestID=case.update.get("RequestID", 1), StartTime=start/MS,
                   EndTime=(start+duration)/MS, MatIDList=[case.materials[i]["ID"] for i in members],
                   StepIDList=[steps[i] for i in members],
                   TaskID=[case.materials[i]["TaskID"] for i in members],
                   PJobName=[case.materials[i]["PJobName"] for i in members])
        row.update(fields)
        moves.append(row)
        return start+duration

    def turn(r, dst, now):
        """按整机实时载荷选择转位时长，手槽与片号逐个对齐。"""
        robot, prev = case.resources[r], positions[r]
        if prev == dst:
            return now
        duration = case.travel[robot,prev,dst,int(bool(hands[r]))]
        positions[r] = dst
        return emit(5,robot,now,duration,tuple(hands[r].values()),Robot=robot,
                    RobotSlotList=list(hands[r]),SrcStationList=[prev],DestStationList=[dst])

    def empty_clean(stage, i, tasks):
        """在该 PM 的上次关门后执行各项空腔清洁，保留零秒动作。"""
        mat = case.materials[i]
        pm = stage.pm[i]
        idx = case.idx[pm]
        for task in tasks:
            start = clocks[idx] + ticks(task.idle_min)
            clocks[idx] = emit(9, pm, start, stage.durations[pm, task.recipe], SlotList=[1],
                               CleanTaskName=task.name, IsLastCleanTaskMove=True,
                               CleanRecipe=task.recipe, ProcessRecipe=task.recipe,
                               PJobName=[mat["PJobName"]], TaskID=[mat["TaskID"]])

    def serve(r, station, i, pick, now):
        """开门、执行单片取放、关门。对于等效空槽按最小物理编号落位。"""
        robot = case.resources[r]
        pre,op,post = case.service[robot,station,"Pick" if pick else "Place"]
        hand = hands[r]
        if pick:
            arm = next(k for k in range(1,r+2) if k not in hand)
        else:
            arm = next(k for k,w in hand.items() if w==i)
        if station not in slots:
            slot = case.materials[i]["SlotID"]
        elif pick:
            slot = next(k for k,w in slots[station].items() if w==i)
            del slots[station][slot]
        else:
            slot = next(k for k in case.topo["Stations"][station]["Slots"] if k not in slots[station])
            slots[station][slot] = i
        idx = case.idx[station]
        # 开门是站点动作，尽量贴近交接。目标片可能仍在上一站取片。
        begin = max(now,clocks[idx]+pre)
        t = emit(6,station,begin-pre,pre,SlotList=[slot],RelatedActionType=int(pick),RelatedRobotType=r)
        steps[i] += 1
        if pick:
            hand[arm] = i
            t = emit(0,robot,t,op,[i],Robot=robot,RobotSlotList=[arm],SrcStationList=[station],SrcSlotList=[slot])
        else:
            del hand[arm]
            t = emit(1,robot,t,op,[i],Robot=robot,RobotSlotList=[arm],DestStationList=[station],DestSlotList=[slot])
        clocks[idx] = emit(7,station,t,post,SlotList=[slot])
        return t

    for e in path:
        i,r,s = e.i,e.r,e.station
        robot = case.resources[r]
        expected = e.advance(clocks)
        idx = case.idx[s]
        a = clocks[r]
        if s in sides and sides[s] != robot:
            clocks[idx] = emit(10,s,clocks[idx],case.pressure[s,robot],tuple(slots[s].values()),SlotList=list(slots[s]),
                     LastState=sides[s],CurState=robot,
                     PrePrepareType="PumpTime" if r else "VentTime")
            sides[s] = robot
        if e.op == "I":
            port = case.ports[i]
            a = serve(r,port,i,True,turn(r,port,a))
        a = turn(r,s,a)
        if e.op == "B":
            stage = case.stages[e.stage]
            empty_clean(stage, i, stage.before[i])
        elif e.op == "C":
            stage = case.stages[e.stage]
            process = processes.pop(s)
            # 有时间窗时，将加工移到闭门区间末端，保留完整工艺、开门和取片时间。
            # PM 内只有这一片，移动不影响机器人时钟，也不推迟任一后续动作。
            if stage.residency[i] >= 0 or stage.qtime[i] >= 0:
                prepare = case.service["VTR", s, "Pick"][0]
                if 0 <= stage.residency[i] < prepare:
                    raise ValueError(f"{s} 驻留上限短于取片开门时间")
                end = max(clocks[idx], a-prepare)
                process.update(StartTime=(end-stage.proc[i])/MS, EndTime=end/MS)
                clocks[idx] = end
        a = serve(r,s,i,e.op in "ACO",a)
        if e.op == "O":
            port = case.ports[i]
            a = serve(r,port,i,False,turn(r,port,a))
        elif e.op in ("B", "C"):
            trip = case.trips[i]
            step = 4 if trip.clean else stage.step_id
            if steps[i] != step + int(e.op == "C") or s != stage.pm[i]:
                raise ValueError(f"晶圆 {i} 在 {s} 的工序顺序不正确")
            if e.op == "B":
                clocks[idx] = emit(9,s,clocks[idx],stage.proc[i],[i],SlotList=[1],ProcessRecipe=stage.recipe[i])
                processes[s] = moves[-1]
                if trip.clean:
                    processes[s].update(CleanTaskName=trip.clean.name, CleanRecipe=stage.recipe[i],
                                        IsLastCleanTaskMove=True)
            else:
                empty_clean(stage, i, stage.after[i])
        clocks[r] = a
        if tuple(clocks) != expected:
            raise ValueError(f"时钟不一致 {e}, {expected}, {clocks}")
    if (steps != [len(m["Route"]["RouteSteps"])-1 for m in case.materials]
            or processes or any(hands) or any(slots.values())):
        raise ValueError("未排空或物料未完成路线")
    moves.sort(key=lambda m:(m["StartTime"],m["EndTime"]))
    last = {}
    last_use = {}
    for mid,m in enumerate(moves,1):
        if m["MoveType"] == 9:
            last_use[m["TaskID"][0], m["ModuleName"]] = m
        keys = {("module",m["ModuleName"])}
        keys.update(("wafer",w) for w in m["MatIDList"])
        if m["MoveType"] in (0,1):
            keys.add(("module",(m.get("SrcStationList") or m["DestStationList"])[0]))
        m.update(MoveID=mid,PreMoveID=sorted({last[k] for k in keys if k in last}))
        if any(moves[k-1]["EndTime"] > m["StartTime"] for k in m["PreMoveID"]):
            raise ValueError(f"动作 {mid} 的依赖时间冲突")
        for key in keys:
            last[key] = mid
    for move in last_use.values():
        move["IsLastMove"] = True
    return moves
