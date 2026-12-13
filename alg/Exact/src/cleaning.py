"""将产品 PJob 的首尾清洁及 Dummy 库存编译成固定发片队列。

一个 Trip 是从端口出发至回原槽的一趟行程。产品依次经过所有加工组，
Dummy 只访问目标 PM。复用同一物理片时，下一趟必须等待前一趟归库。
"""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from itertools import groupby


@dataclass(frozen=True, slots=True)
class Clean:
    """空腔或带片清洁的配方引用。次数和尾随配方仅用于带片任务。"""
    name: str
    recipe: str
    count: int = 0
    tail: str = ""
    idle_min: float = 0


@dataclass(slots=True)
class Trip:
    """产品序号只对产品计数，Dummy 不消耗产品选腔轮转相位。"""
    material: dict
    product: int | None
    pm: str = ""
    clean: Clean | None = None
    ordinal: int = 0
    returned: int = 0

    def return_entry(self):
        """按归属 PJob 和 PM 输出单趟清洁序号，保留原始物理片号。"""
        mat = self.material
        return dict(TaskID=mat["TaskID"], PJobName=mat["PJobName"], RouteRecipe=mat["Route"],
                    CleanTaskName=self.clean.name, AlgorithmCount=self.ordinal)


def job_cleans(route, phase):
    """解析逐腔 IdleTime 规则，拒绝无法按单个任务解释的复合条件。"""
    result = {}
    for pm, rules in (route.get(phase) or {}).items():
        if not rules:
            continue
        if len(rules) != 1 or len(rules[0]["ExecuteOrder"]) != 1:
            raise ValueError(f"{pm} 的 {phase} 只支持一条清洁条件")
        rule, = rules
        order, = rule["ExecuteOrder"]
        tasks = rule["CheckConditions"][order["Alias"]]
        if (len(tasks) != 1 or order.get("PreJuge") or order["StateVariableName"] != "IdleTime"
                or not order["ThresholdValueList"]):
            raise ValueError(f"{pm} 的 {phase} 要求单条 IdleTime 条件")
        task, = tasks
        count = task.get("MaterialCount", 0)
        tail = task.get("EmptyCleanRecipeAfterMaterial") or ""
        expected = "PreClean" if phase == "PrePJob" else "PostClean"
        if count and phase == "PrePJob":
            expected = "PreWacClean" if tail else "PreDummyClean"
        if (task["TaskName"] != expected or not isinstance(count, int) or count < 0
                or (not count and tail) or (count and phase != "PrePJob")):
            raise ValueError(f"{pm} 的 {phase} 清洁类型、次数或尾随配方不匹配")
        minimum = order["ThresholdValueList"][0]
        if minimum < 0 or (minimum and expected != "PreClean"):
            raise ValueError(f"{pm} 的 {expected} 不支持当前 IdleTime 下限")
        result[pm] = Clean(expected, task["CleanRecipe"], count, tail, minimum)
    return result


def dummy_route(owner, stock, pm, clean, ordinal):
    """从产品路线保留进出锁及机械手，只重建一段带片工艺和首尾库存槽。"""
    route = owner["Route"]
    source = route["RouteSteps"]
    process = next(s for s in source if s["NeedProcess"] and
                   any(v["StationName"] == pm for v in s["Visits"]))
    steps = deepcopy(source[:4] + [process] + source[-4:])
    for i, step in enumerate(steps):
        step.update(StepID=i, PostStepID=[i+1] if i+1 < len(steps) else [])
        if step["NeedProcess"]:
            visit = next(v for v in step["Visits"] if v["StationName"] == pm)
            visit.update(ProcessRecipe=clean.recipe, BeforeInPM=[], AfterOutPM=[],
                         QTimeLimit=-1, ResidencyConstraint=-1)
            step["Visits"] = [visit]
        elif i in (0, len(steps)-1):
            step["Visits"] = [dict(step["Visits"][0], StationName=stock["SrcPortName"],
                                   SlotID=[stock["SlotID"]])]
    name = f"{owner['PJobName']}_dummy_{pm}_{ordinal}"
    return dict(route, Name=name, RouteSteps=steps, PrePJob={}, PostPJob={}, PostCJob={},
                BoundedStepIDs=[])


def build_trips(products, inventory, groups, jobs):
    """按产品 ID 分批，在每个 PJob 首片前按轮次插入该批实际用腔的清洁趟次。

    返回行程和各 PJob 的首尾任务。库存先选可达且已分配趟次最少的物理片。
    returned 为发片前至少应完成的回盒数，由两套状态转移共同检查。
    """
    trips, before, after = [], {}, {}
    usage, returned = Counter(), Counter()
    for job, rows in groupby(enumerate(products), key=lambda row: row[1]["PJobName"]):
        batch = list(rows)
        owner = batch[0][1]
        route = jobs.get(job, owner["Route"])
        if job in before:
            raise ValueError(f"要求 PJob {job} 的产品在 FIFO 中连续")
        if route.get("PostCJob"):
            raise ValueError("暂不支持 PostCJob 清洁")
        before[job] = job_cleans(route, "PrePJob")
        after[job] = job_cleans(route, "PostPJob")
        # 只给该批确实使用的 PM 安排带片清洁，按各工序的实际选腔顺序轮转。
        used = dict.fromkeys(group[i % len(group)] for group in groups for i, _ in batch)
        tasks = {pm: before[job][pm] for pm in used if pm in before[job] and before[job][pm].count}
        for ordinal in range(1, max((task.count for task in tasks.values()), default=0)+1):
            for pm, task in tasks.items():
                if ordinal > task.count:
                    continue
                eligible = [m for m in inventory if m["NeedSchedule"] and m.get("Usage", 2) in (0, 2)
                            and (not m.get("AccessiblePM") or pm in m["AccessiblePM"])]
                if not eligible:
                    raise ValueError(f"{job} 在 {pm} 缺少可达的 Dummy 库存")
                stock = min(eligible, key=lambda m: (usage[m["ID"]], m["ID"]))
                mid = stock["ID"]
                material = dict(stock, TaskID=owner["TaskID"], PJobName=job,
                                Route=dummy_route(owner, stock, pm, task, ordinal))
                trips.append(Trip(material, None, pm, task, ordinal, returned[mid]))
                returned[mid] = len(trips)
                usage[mid] += 1
        trips.extend(Trip(mat, i) for i, mat in batch)
    return trips, before, after
