"""将标准 init/update 映射为 FIFO 工单、配方和设备时间。"""
from collections import Counter
from .cleaning import Clean, build_trips

MS = 1000


def ticks(seconds):
    """转为整数毫秒，拒绝精度损失。"""
    raw = seconds * MS
    if abs(round(raw) - raw) > 1e-5:
        raise ValueError(f"设备时间精度超过毫秒 {seconds}")
    return round(raw)


def recipe_key(recipes, pm, name):
    """平台给逐盒编辑的配方生成独立名字，按引用解析后比较实际工艺参数。"""
    recipe = recipes.get((pm, name))
    if recipe is None:
        raise ValueError(f"{pm} 缺少配方 {name}")
    return ticks(recipe["Time"]), recipe.get("ProcessType", ""), tuple(sorted(recipe.get("Weight", {}).items()))


def route_key(mat, recipes):
    """识别 LP、锁和依次经过的 PM 组。组内是备选腔，组间必须经 VTR 搬运。"""
    route = mat["Route"]
    if route.get("PostCJob"):
        raise ValueError("暂不支持 PostCJob 清洁")
    steps = route["RouteSteps"]
    port = mat["SrcPortName"]
    last = len(steps) - 1
    pm_steps = range(4, last - 3, 2)
    if (last < 8 or last % 2 or [i for i,s in enumerate(steps) if s["NeedProcess"]] != list(pm_steps)
            or any(s["StepID"] != i or s["PostStepID"] != ([i+1] if i < last else [])
                   or not s["Visits"] for i,s in enumerate(steps))):
        raise ValueError("要求 LP → ATR → 锁 → VTR → (PM → VTR) 一次或多次 → 锁 → ATR → 原 LP")
    names = [tuple(v["StationName"] for v in s["Visits"]) for s in steps]
    fixed = [(0, port, [mat["SlotID"]]), (1, "ATR", [1]),
             (last-1, "ATR", [1]), (last, port, [mat["SlotID"]])]
    fixed.extend((i, "VTR", [1, 2]) for i in range(3, last-2, 2))
    for i, name, slots in fixed:
        # 平台给多端口通用路线绑定当前盒后，可能保留多条相同的 LP Visit。
        allowed = {k for v in steps[i]["Visits"] for k in v["SlotID"]}
        if set(names[i]) != {name} or not set(slots).issubset(allowed):
            raise ValueError("要求 ATR 单手、VTR 双手，产品回到原端口原槽")
    for i in (2, last-2):
        if not set(names[i]) <= {"LA", "LB"} or any(set(v["SlotID"]) != {1,2} for v in steps[i]["Visits"]):
            raise ValueError("进出锁须为允许双槽的 LA 或 LB")
    if any(v.get("BeforeInPM") or v.get("MoveTimeOffset") or (i not in pm_steps and v.get("AfterOutPM"))
           for i, step in enumerate(steps) for v in step["Visits"]):
        raise ValueError("不支持 BeforeInPM、非 PM 清洁或额外搬运偏移")
    groups = tuple(names[i] for i in pm_steps)
    pms = [pm for group in groups for pm in group]
    if len(set(pms)) != len(pms):
        raise ValueError("同一 PM 不能重复出现或跨工序复用，暂不支持重入路线")
    if len(pms) > 4 or any(v["SlotID"] != [1] for i in pm_steps for v in steps[i]["Visits"]):
        raise ValueError("路线总计支持至多 4 个单槽 PM")
    products = tuple(stage_key(steps[i]["Visits"], recipes) for i in pm_steps)
    return tuple(sorted(names[2])), tuple(sorted(names[last-2])), groups, products


def stage_key(visits, recipes):
    """按实际配方参数比较同一工序的多个盒，忽略配方名和计数器别名。"""
    products = []
    for visit in visits:
        pm = visit["StationName"]
        rules = visit.get("AfterOutPM") or []
        wac = None
        if rules:
            if len(rules) != 1 or len(rules[0]["ExecuteOrder"]) != 1:
                raise ValueError("仅支持单条 WacClean 规则")
            order = rules[0]["ExecuteOrder"][0]
            tasks = rules[0]["CheckConditions"][order["Alias"]]
            if (len(tasks) != 1 or tasks[0]["TaskName"] != "WacClean" or tasks[0].get("MaterialCount")
                    or order["StateVariableName"] != "ProcessCount" or order.get("PreJuge")):
                raise ValueError("AfterOutPM 仅支持按 ProcessCount 触发的空腔 WacClean")
            wac = (recipe_key(recipes, pm, tasks[0]["CleanRecipe"]),
                   tuple(order["ThresholdValueList"]), tuple(tasks[0].get("UpdateStateVariables", [])))
        products.append((recipe_key(recipes, pm, visit["ProcessRecipe"]), wac))
    if len({bool(clean) for _, clean in products}) != 1:
        raise ValueError("并行 PM 必须统一使用 NoClean 或 WacClean")
    return tuple(products)


class Stage:
    """一道工序的 FIFO。queue 存全局行程序号，rank 反查组内队列位置。"""

    def __init__(self, step_id, names, trips, recipes, before, after):
        """按实际访问计算空腔清洁边界，带片清洁本身作为独立的 PM 访问。"""
        self.step_id = step_id
        self.names = names
        self.queue, self.rank = [], {}
        n = len(trips)
        self.pm, self.proc, self.recipe = [""]*n, [0]*n, [""]*n
        self.before, self.after = [[] for _ in trips], [[] for _ in trips]
        self.prepare, self.clean, self.clean_recipe = [0]*n, [0]*n, [""]*n
        self.residency, self.qtime = [-1]*n, [-1]*n
        self.required = [0]*n
        last_visit, last_product = {}, {}
        counts = Counter()
        for i, trip in enumerate(trips):
            mat = trip.material
            if trip.clean and trip.pm not in names:
                continue
            step = 4 if trip.clean else step_id
            choice = 0 if trip.clean else trip.product % len(names)
            visit = mat["Route"]["RouteSteps"][step]["Visits"][choice]
            pm, name = visit["StationName"], visit["ProcessRecipe"]
            self.rank[i] = len(self.queue)
            self.queue.append(i)
            self.required[i] = last_visit.get(pm, 0)
            last_visit[pm] = len(self.queue)
            self.pm[i], self.recipe[i] = pm, name
            self.proc[i] = ticks(recipes[pm, name]["Time"])
            if trip.clean:
                if trip.clean.tail:
                    self.after[i].append(Clean(trip.clean.name, trip.clean.tail))
                continue
            self.residency[i] = ticks(visit.get("ResidencyConstraint", -1))
            self.qtime[i] = ticks(visit.get("QTimeLimit", -1))
            job = mat["PJobName"]
            key = job, pm
            pre = before[job].get(pm)
            if key not in last_product and pre and not pre.count:
                self.before[i].append(pre)
            last_product[key] = i
            if visit.get("AfterOutPM"):
                rule, = visit["AfterOutPM"]
                order, = rule["ExecuteOrder"]
                task, = rule["CheckConditions"][order["Alias"]]
                counts[key] += recipes[pm, name]["Weight"]["ProcessCount"]
                if counts[key] >= order["ThresholdValueList"][0]:
                    self.clean_recipe[i] = task["CleanRecipe"]
                    self.after[i].append(Clean(task["TaskName"], task["CleanRecipe"]))
                    counts[key] = 0
        # 同一片到期的周期 WAC 先于其 PJob 尾清洁，下一批首清洁在二者之后。
        for (job, pm), i in last_product.items():
            if pm in after[job]:
                self.after[i].append(after[job][pm])
        self.durations = {(self.pm[i], task.recipe): recipe_key(recipes, self.pm[i], task.recipe)[0]
                          for i in self.queue for task in self.before[i]+self.after[i]}
        for i in self.queue:
            self.prepare[i] = sum(ticks(t.idle_min)+self.durations[self.pm[i], t.recipe] for t in self.before[i])
            self.clean[i] = sum(self.durations[self.pm[i], t.recipe] for t in self.after[i])


class Problem:
    """由平台当前请求构造同一条工艺路线的空机首排。"""

    def __init__(self, topo, update):
        """解析设备初态和产品路线，跨盒连续轮转分配加工腔。"""
        self.topo, self.update = topo, update
        inventory, products = [], []
        for mat in sorted(update["Materials"], key=lambda m: m["ID"]):
            is_dummy = topo["Stations"][mat["SrcPortName"]]["Type"] == "DummyPort"
            (inventory if is_dummy else products).append(mat)
        if (update["CurrentTime"] != 0 or update.get("MoveStates") or update.get("RemoveList")
                or any(m["StepID"] or m["CurrentModuleName"] != m["SrcPortName"] for m in update["Materials"])
                or any(not m["NeedSchedule"] for m in products)):
            raise ValueError("仅支持空机首排。请设为单轮、每盒 CJobCycle = 1")
        if not 1 <= len(products) <= 75:
            raise ValueError("首排支持 1 到 75 片产品晶圆")
        recipes = {(r["ModuleName"], r["Name"]): r for r in update["ProcessRecipes"]}
        key = route_key(products[0], recipes)
        for mat in products[1:]:
            other = route_key(mat, recipes)
            if other[:3] != key[:3]:
                raise ValueError(f"{mat['PJobName']} 的进出锁或 PM 候选顺序与首片不同")
            for group, original, changed in zip(key[2], key[3], other[3]):
                for pm, first, current in zip(group, original, changed):
                    if first != current:
                        field = "加工配方参数" if first[0] != current[0] else "WAC 清洁参数"
                        raise ValueError(f"{mat['PJobName']} 在 {pm} 的{field}与首片不同")
        self.locks_in, self.locks_out, groups, parameters = key
        self.wac = any(clean is not None for group in parameters for _, clean in group)
        self.pm_names = tuple(pm for group in groups for pm in group)
        jobs = {j["JobName"]: j["OriginRoute"] for j in update["ProcessJobs"]}
        self.trips, before, after = build_trips(products, inventory, groups, jobs)
        self.materials = [t.material for t in self.trips]
        self.n = len(self.trips)
        if self.n > 255:
            raise ValueError("产品与 Dummy 合计最多 255 趟")
        self.stages = tuple(Stage(4 + 2*k, group, self.trips, recipes, before, after)
                            for k, group in enumerate(groups))
        self.last_step = len(products[0]["Route"]["RouteSteps"]) - 1
        self.last_stage = [next(k for k, s in enumerate(self.stages) if t.pm in s.names)
                           if t.clean else len(self.stages)-1 for t in self.trips]
        # 每趟都经过两台机械手和进出锁，只有实际访问的工序才生成 B/C。
        self.final_counts = (self.n,)*3 + tuple(len(s.queue) for s in self.stages for _ in range(2)) + (self.n,)
        self.order_count = sum(self.final_counts)
        if len(self.stages) == 1:
            # 保留既有单工序实验和报告读取的逐片字段。
            stage = self.stages[0]
            self.pm, self.proc, self.recipe = stage.pm, stage.proc, stage.recipe
            self.clean, self.clean_recipe = stage.clean, stage.clean_recipe
        self.locks = tuple(sorted(set(self.locks_in + self.locks_out)))
        if self.locks_in == self.locks_out:
            self.mode = "shared" if len(self.locks) == 2 else "single"
        elif len(self.locks_in) == len(self.locks_out) == 1:
            self.mode = "split"
        else:
            raise ValueError("只支持双向双通道、单向双通道、双向单通道")
        if any(topo["Stations"][p]["Type"] != "ProcessChamber" or topo["Stations"][p]["Slots"] != [1]
                for p in self.pm_names):
            raise ValueError("PM 候选须为独立的单槽加工腔")
        self.ports = [m["SrcPortName"] for m in self.materials]
        self.resources = ("ATR", "VTR") + self.pm_names + self.locks + tuple(dict.fromkeys(self.ports))
        self.idx = {name: i for i, name in enumerate(self.resources)}
        self.travel, self.service, self.pressure = {}, {}, {}
        self.initial = []
        stations = self.topo["Stations"]
        for robot in ("ATR", "VTR"):
            r = self.topo["Robots"][robot]
            arms = update["Robots"][robot]["ArmInfo"]
            enabled = {k for arm in arms.values() if arm["IsEnable"] for k in arm["SlotIDs"]}
            if not ({1} if robot == "ATR" else {1,2}) <= enabled:
                raise ValueError("请启用 ATR 槽 1 和 VTR 槽 1、2")
            self.initial.append(next(iter(arms.values()))["SlotAtStation"])
            for row in r["PrepTransTime"]:
                src, dst = row["SrcStation"], row["DestStation"]
                self.travel[robot, src, dst, row["TransType"]] = ticks(row["Time"]) if src != dst else 0
            for name, st in stations.items():
                for act in ("Pick", "Place"):
                    if name in r[act + "Time"]:
                        pre = st[act + "PrepareTime"].get(robot, 0)
                        post = st[act + "CompleteTime"].get(robot, 0)
                        self.service[robot, name, act] = tuple(map(ticks, (pre, r[act + "Time"][name], post)))
        for lock in self.locks:
            if update["Stations"][lock]["LastItem"] != "ATR" or stations[lock]["Capacity"] != 2:
                raise ValueError("要求双槽锁初始在大气侧")
            for row in stations[lock]["PrePrepareTime"]:
                self.pressure[lock, row["CurrentItem"]] = ticks(row["Time"])
