"""测试平台标准入口。一次 init 对应一次空机首排，输入来自当前平台会话。"""
import json

from .milp import gp, optimize
from .moves import order_moves
from .problem import MS, Problem, ticks

_topology = None


def init(init_data):
    """接收本次运行的设备拓扑，不访问本地数据集。"""
    global _topology
    _topology = json.loads(init_data) if isinstance(init_data, str) else init_data


def output_for(case, moves):
    """从真实材料编号和回盒动作汇总每片选腔与每盒完工时间。"""
    finished, routes, returns = {}, {}, {}
    for i, trip in enumerate(case.trips):
        mid = str(trip.material["ID"])
        if trip.clean:
            returns.setdefault(mid, []).append(trip.return_entry())
        else:
            routes[mid] = [stage.pm[i] for stage in case.stages]
    for move in moves:
        if (move["MoveType"] == 1 and move["StepIDList"] == [case.last_step]
                and str(move["MatIDList"][0]) in routes):
            task = move["TaskID"][0]
            finished[task] = max(finished.get(task, 0), move["EndTime"])
    result = {
        "MoveList": moves, "Feedback": [], "DummyReturnInfo": returns, "MatIntoPM": routes,
        "JobList": [{"TaskID": task, "JobEndTime": end, "OccupiedBuffer": ""}
                    for task, end in finished.items()],
    }
    warnings = qtime_violations(case, moves)
    if warnings:
        # 平台保存标准 Feedback 字符串。时窗告警与死锁分开，保留完整物理回放。
        first = warnings[0]
        result["Feedback"].append(
            f"QTimeLimit 超限 {len(warnings)} 次，首例为晶圆 {first['MatID']} 工步 {first['StepID']}，"
            f"上限 {first['QTimeLimit']:g} 秒，实际 {first['ActualSeconds']:g} 秒。仅供回放，未满足工艺时限。")
    return result


def qtime_violations(case, moves):
    """单独核对连续产品工艺间隔。物理回放接受计划不代表 QTime 达标。"""
    if not any(t >= 0 for s in case.stages[:-1] for t in s.qtime):
        return []
    index = {t.material["ID"]: i for i, t in enumerate(case.trips) if not t.clean}
    previous, issues = {}, []
    for move in moves:
        if move["MoveType"] != 9 or not move["MatIDList"] or move.get("CleanTaskName"):
            continue
        mid, = move["MatIDList"]
        if mid in previous:
            prev = previous[mid]
            k = (prev["StepIDList"][0]-4)//2
            limit = case.stages[k].qtime[index[mid]]
            elapsed = ticks(move["StartTime"]-prev["EndTime"])
            if 0 <= limit < elapsed:
                issues.append(dict(MatID=mid, StepID=prev["StepIDList"][0], QTimeLimit=limit/MS,
                                   ActualSeconds=elapsed/MS, MoveID=move["MoveID"]))
        previous[mid] = move
    return issues


def update(update_data):
    """只返回已证明模型内最优的排程，工序间时间窗另按真实动作核对并反馈。"""
    if _topology is None:
        raise RuntimeError("请先调用 Gurobi MILP 的 init")
    request = json.loads(update_data) if isinstance(update_data, str) else update_data
    try:
        case = Problem(_topology, request)
        with gp.Env(params={"LogToConsole": 0}) as env:
            plan, stats = optimize(case, env, threads=4)
        if not stats["proven_optimal"]:
            raise RuntimeError(f"Gurobi 未证明最优，状态码 {stats['status']}")
        return output_for(case, order_moves(case, plan))
    except (ValueError, KeyError, RuntimeError, OSError, gp.GurobiError) as error:
        return {"MoveList": [], "JobList": [], "MatIntoPM": {}, "DummyReturnInfo": {},
                "Feedback": [f"调度失败: Gurobi MILP {error}"]}
