"""同质并行单槽 PM 的受限 WAC 周期研究：固定动作词及精确差分定时。

模型为一台双臂 VAC、无限供收交接站 B、零门、无 Dummy、单个无限长 PJob。
普通服务采用前向 Swap；到期服务可原地等待或卸片离开、延后补片。
这里只优化枚举到的固定动作词，不调用生产 Machine，不宣称全局调度最优。
业务依据：独立文档仓库 algorithm/05-cleaning.md、06-process-swap.md、
29-vacuum-cleaning-capacity.md；计数采用 Machine 的已离腔账本。
"""
from dataclasses import asdict, dataclass
from fractions import Fraction
from itertools import product
from time import perf_counter


MAX_PERIOD_SERVICES = 512
MAX_ENUMERATED_POLICIES = 1000
MAX_REFILL_DELAY_PER_CHAMBER = 2


@dataclass(frozen=True)
class Parameters:
    """教学整数输入；时间单位秒，m 为 PM 数、K 为每腔 WAC 阈值。"""

    m: int = 3
    p: int = 60
    C: int = 120
    K: int = 2
    a: int = 5
    d: int = 2

    def __post_init__(self):
        """拒绝超出当前研究边界的输入，不进行隐式舍入。"""
        if any(type(value) is not int for value in asdict(self).values()):
            raise ValueError("所有参数必须为整数")
        if not 1 <= self.m <= 3 or not 1 <= self.K <= 25:
            raise ValueError("当前仅支持 m=1..3、K=1..25")
        if self.a <= 0 or min(self.p, self.C, self.d) < 0:
            raise ValueError("a 必须为正，其余时间必须非负")


def periodic_word(parameters, phases, delay, state_limit=20000, skip_mask=None):
    """生成 FIFO 服务词；delay=-1 表示原地等待，否则延后指定卸片次数补片。

    状态保存驻腔片 FIFO 队列、已离腔计数及待补腔的有限年龄。遇到全空则补片。
    返回首次循环的动作词及循环起始状态；状态预算耗尽明确报错，不截断伪造周期。
    skip_mask 按 PM 位选择哪些到期服务撤销当轮入片；其余到期服务原地等待。
    撤销仅推迟补片，不减少长期产品总数。此构造证明周期状态合法，
    不证明从空机冷启动到达给定清洁相位。
    """
    queue = tuple(range(parameters.m))
    skip_mask = (1 << parameters.m)-1 if skip_mask is None else skip_mask
    counts = tuple(phases)
    pending = ()
    seen, history = {}, []
    while True:
        state = (queue, counts, pending)
        if state in seen:
            return history[seen[state]:], state, seen[state]
        if len(seen) >= state_limit:
            raise ValueError("周期状态枚举超过 state_limit，候选未求解")
        seen[state] = len(history)
        mutable_counts = list(counts)
        if pending and (not queue or pending[0][1] >= delay):
            chamber = pending[0][0]
            history.append({"kind": "refill", "pm": chamber, "due": False})
            queue += (chamber,)
            pending = pending[1:]
            mutable_counts[chamber] = 0
        else:
            chamber = queue[0]
            queue = queue[1:]
            mutable_counts[chamber] += 1
            due = mutable_counts[chamber] == parameters.K
            pending = tuple((pm, min(age + 1, delay)) for pm, age in pending)
            if due and delay >= 0 and skip_mask & (1 << chamber):
                history.append({"kind": "unload", "pm": chamber, "due": True})
                pending += ((chamber, 0),)
            else:
                history.append({"kind": "swap", "pm": chamber, "due": due})
                queue += (chamber,)
                if due:
                    mutable_counts[chamber] = 0
        counts = tuple(mutable_counts)


def service_geometry(parameters, service):
    """返回服务总时长和 PM 取放偏移；服务前后均在 B 且双手为空。"""
    a, d = parameters.a, parameters.d
    if service["kind"] == "swap":
        cleaning = parameters.C if service["due"] else 0
        return 4*a + 2*d + cleaning, a+d, 2*a+d+cleaning
    if service["kind"] == "unload":
        return 2*a+2*d, d, None
    return 2*a+2*d, None, a+d


def event_constraints(parameters, word):
    """构造 x[v] >= x[u] + lag - shift*P，包含 VAC、加工和清洁约束。"""
    geometry = [service_geometry(parameters, item) for item in word]
    edges = []
    size = len(word)
    for index, (duration, _, _) in enumerate(geometry):
        edges.append((index, (index+1) % size, duration, int(index == size-1), "VAC"))
    for chamber in range(parameters.m):
        visits = [index for index, item in enumerate(word) if item["pm"] == chamber]
        for index in visits:
            _, pick, place = geometry[index]
            if pick is not None:
                previous = next((other for other in reversed(visits) if other < index and geometry[other][2] is not None), None)
                if previous is None:
                    previous = next(other for other in reversed(visits) if geometry[other][2] is not None)
                lag = geometry[previous][2] + parameters.a + parameters.p - pick
                edges.append((previous, index, lag, int(previous >= index), "PROCESS"))
            if word[index]["kind"] == "refill":
                previous = next((other for other in reversed(visits) if other < index and word[other]["kind"] == "unload"), None)
                if previous is None:
                    previous = next(other for other in reversed(visits) if word[other]["kind"] == "unload")
                lag = geometry[previous][1] + parameters.a + parameters.C - place
                edges.append((previous, index, lag, int(previous >= index), "WAC"))
    return geometry, edges


def relax_constraints(size, edges, period):
    """用整数缩放 Bellman-Ford 返回可行势或一个严格正环，避免浮点判定。"""
    denominator = period.denominator
    values, predecessor = [0]*size, [None]*size
    changed = None
    for _ in range(size):
        changed = None
        for edge_index, (source, target, lag, shift, _) in enumerate(edges):
            required = values[source] + lag*denominator - shift*period.numerator
            if required > values[target]:
                values[target] = required
                predecessor[target] = edge_index
                changed = target
        if changed is None:
            origin = values[0]
            return [Fraction(value-origin, denominator) for value in values], None
    cursor = changed
    for _ in range(size):
        cursor = edges[predecessor[cursor]][0]
    first, cycle = cursor, []
    while True:
        edge_index = predecessor[cursor]
        cycle.append(edge_index)
        cursor = edges[edge_index][0]
        if cursor == first:
            return None, cycle


def solve_word(parameters, word, iteration_limit=1000):
    """精确求固定词最小周期，返回有理数势与临界环证书；不做时间离散化。

    每个正环给出必要下界 sum(lag)/sum(shift)。反复提高到当前证书下界，
    直到同一周期存在可行势；上下界相等即证明固定词最优。迭代限额明确失败。
    """
    if not word or len(word) > MAX_PERIOD_SERVICES:
        raise ValueError(f"周期服务数必须为1..{MAX_PERIOD_SERVICES}；超限候选未求解")
    geometry, edges = event_constraints(parameters, word)
    period = Fraction(sum(item[0] for item in geometry))
    certificate = list(range(len(word)))
    for iteration in range(iteration_limit):
        offsets, cycle = relax_constraints(len(word), edges, period)
        if offsets is not None:
            return period, offsets, edges, certificate, iteration+1
        total_lag = sum(edges[index][2] for index in cycle)
        total_shift = sum(edges[index][3] for index in cycle)
        if total_shift <= 0:
            raise ValueError("固定词含不可行零周期正环")
        period = Fraction(total_lag, total_shift)
        certificate = cycle
    raise ValueError("精确定时达到 iteration_limit，候选未求解")


def phase_choices(parameters, exhaustive=False):
    """研究族固定首相位为零；大 K 默认仅枚举明确列出的代表相位。

    固定首相位属于策略族定义，不作为任意周期均有此表示的完备性证明。
    exhaustive 仅穷举该受限域中其余 PM 的相位。
    """
    choices = list(range(parameters.K)) if exhaustive or parameters.K <= 5 else sorted({0, parameters.K//3, 2*parameters.K//3, parameters.K-1})
    return [(0,)+rest for rest in product(choices, repeat=parameters.m-1)]


def enumerate_candidates(parameters, delays=None, exhaustive_phases=False, skip_masks=None):
    """完整求解指定有限族并附逐候选耗时；同构重复词仅计算一次但保留来源。

    为控制多周期词规模，混合 PM 掩码仅支持 K<=5，且仅采用全零初始相位。
    全到期跳过补片的掩码继续采用 phase_choices；这些限制公开列入 enumeration。
    """
    from .vacuum_cleaning_validation import make_witness, validate_witness

    delays = sorted(set(delays if delays is not None else [0, 1, parameters.m, 2*parameters.m]))
    if any(type(delay) is not int or not 0 <= delay <= MAX_REFILL_DELAY_PER_CHAMBER*parameters.m for delay in delays):
        raise ValueError("延后卸片次数必须为0..2m的整数")
    masks = sorted(set(skip_masks if skip_masks is not None else [(1 << parameters.m)-1]))
    if any(type(mask) is not int or not 1 <= mask < (1 << parameters.m) for mask in masks):
        raise ValueError("skip_masks 必须为有效非空 PM 位掩码")
    all_chambers_mask = (1 << parameters.m)-1
    if parameters.K > 5 and any(mask != all_chambers_mask for mask in masks):
        raise ValueError("混合 PM 补片掩码目前仅支持 K<=5；较大 K 请使用全 PM 到期跳过补片族")
    candidates, signatures = [], {}
    phases = phase_choices(parameters, exhaustive_phases)
    attempted = 0
    policies = [(-1, 0)]+list(product(delays, masks))
    planned = len(phases)*(1+len(delays)*int(all_chambers_mask in masks))+len(delays)*sum(mask != all_chambers_mask for mask in masks)
    if planned > MAX_ENUMERATED_POLICIES:
        raise ValueError(f"策略来源组合超过{MAX_ENUMERATED_POLICIES}项；请缩小相位或延后规则")
    for phase, (delay, skip_mask) in product(phases, policies):
        if skip_mask not in (0, all_chambers_mask) and any(phase):
            continue
        attempted += 1
        started = perf_counter()
        word, state, transient = periodic_word(parameters, phase, delay, skip_mask=skip_mask)
        signature = tuple((item["kind"], item["pm"], item["due"]) for item in word)
        source = {"phases": list(phase), "delayUnloads": delay, "skipMask": skip_mask, "discardedTransientServices": transient}
        if signature in signatures:
            signatures[signature]["sources"].append(source)
            continue
        period, offsets, edges, certificate, iterations = solve_word(parameters, word)
        outputs = sum(item["kind"] != "refill" for item in word)
        witness = make_witness(parameters, word, state, period, offsets)
        validation = validate_witness(parameters, witness)
        if not validation["valid"]:
            raise AssertionError(validation)
        item = {
            "id": f"candidate-{len(candidates):04d}",
            "family": "wait-at-pm" if delay == -1 else "leave-clean-refill",
            "sources": [source], "periodSeconds": float(period),
            "periodExact": [period.numerator, period.denominator],
            "wafersPerPeriod": outputs, "secondsPerWafer": float(period/outputs),
            "wph": float(3600*outputs/period), "services": word,
            "suppressedRefills": sum(service["kind"] == "unload" for service in word),
            "unloadCount": sum(service["kind"] == "unload" for service in word),
            "refillCount": sum(service["kind"] == "refill" for service in word),
            "waitingCleanSwaps": sum(service["kind"] == "swap" and service["due"] for service in word),
            "inputCount": sum(service["kind"] != "unload" for service in word),
            "outputCount": outputs,
            "serviceStartSeconds": list(map(float, offsets)),
            "criticalCycle": [{"source": edges[index][0], "target": edges[index][1], "lag": edges[index][2], "periodShift": edges[index][3], "reason": edges[index][4]} for index in certificate],
            "optimality": "exact-fixed-word", "timingIterations": iterations,
            "validation": validation, "witness": witness,
            "solveSeconds": perf_counter()-started,
        }
        candidates.append(item)
        signatures[signature] = item
    baseline = min((item for item in candidates if item["family"] == "wait-at-pm"), key=lambda item: item["secondsPerWafer"])
    best = min(candidates, key=lambda item: item["secondsPerWafer"])
    lower = max(Fraction(4*parameters.a), Fraction(parameters.p+2*parameters.a, parameters.m)+Fraction(parameters.C, parameters.m*parameters.K))
    return {
        "schemaVersion": 1, "parameters": asdict(parameters),
        "scope": {"doors": "zero", "pjob": "one-infinite", "fifo": True, "strictPmRotation": False, "coldStartReachabilityProved": False, "optimality": "enumerated-policy-family-only", "resourceBound": "all-schedules-necessary-bound-zero-door", "skipMeaning": "cancel-current-infeed-and-refill-later", "boundaryStation": "unlimited-B-with-timed-pick-place-no-LL-capacity"},
        "enumeration": {"phases": [list(phase) for phase in phases], "phaseDomain": "first-pm-phase-zero", "mixedMaskPhaseDomain": "all-zero-only-K-at-most-5", "delays": delays, "skipMasks": masks, "attempted": attempted, "uniqueWords": len(candidates), "complete": True, "exhaustivePhases": exhaustive_phases or parameters.K <= 5, "limits": {"periodServices": MAX_PERIOD_SERVICES, "policySources": MAX_ENUMERATED_POLICIES, "delayUnloads": MAX_REFILL_DELAY_PER_CHAMBER*parameters.m}},
        "baselineId": baseline["id"], "bestId": best["id"],
        "baselineWph": baseline["wph"], "bestWph": best["wph"],
        "improvementPercent": 100*(best["wph"]/baseline["wph"]-1),
        "resourceLowerSecondsPerWafer": float(lower), "resourceUpperWph": float(3600/lower),
        "noCleaningSwapSecondsPerWafer": max(4*parameters.a+2*parameters.d, (parameters.p+2*parameters.a)/parameters.m),
        "candidates": candidates,
    }
