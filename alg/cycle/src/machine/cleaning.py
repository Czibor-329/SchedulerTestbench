"""清洁计数、作业边界和空腔服务生成。"""
from __future__ import annotations
from collections import Counter, defaultdict
from typing import Optional
from src.model import Problem, Stage, Wafer
from src.machine.state import MachineState, SlotPhase, DoorState, MaterialState, is_doorless_station
from src.protocol import PROCESS_MOVE, RobotAction, cleaning_fields
from src.machine.dispatch import _matching_specs, release_predecessors
from src.machine.budget import ActionBudgetShield


def counter_key(problem: Problem, station: str, pjob: str) -> str | tuple[str, str]:
    """单腔按 PM/PJob 隔离；双腔逻辑对片沿用 PM 全局周期。"""
    chamber = problem.chambers.get(station)
    if chamber and (
        chamber.type.casefold() == "multiprocesschamber"
        or ("process" in chamber.type.casefold() and chamber.capacity > 1)
    ):
        return station
    return (station, pjob)


def seed_process_counters(problem: Problem) -> dict[tuple[str, str], int]:
    """把单腔初始快照归属到明确 PJob；无归属且多 PJob 共用时不猜测。"""
    result = {}
    owners = {}
    for wafer in problem.wafers:
        for stage in wafer.stages:
            if (
                (stage.stage_type == "process" or stage.completed_process)
                and not stage.dummy_owner
                and stage.clean_trigger > 0
            ):
                for station in stage.stations:
                    owners.setdefault(station, set()).add(wafer.pjob_name)
    for station, value in problem.initial_process_visits.items():
        names = set(problem.initial_process_visit_owners.get(station, ()))
        names &= owners.get(station, set())
        if not names and len(owners.get(station, ())) == 1:
            names = set(owners[station])
        for pjob in names:
            key = counter_key(problem, station, pjob)
            if isinstance(key, tuple):
                result[key] = value
    return result


def restore_process_counters(
    problem: Problem,
    state: MachineState,
) -> dict[str | tuple[str, str], int]:
    """由会话初值及累计已提交加工历史恢复已出片次数，返回独立账本。

    标准快照是最后一个 PJob 的投影。已有历史时，新 PJob 从零开始，
    老 PJob 从会话初值继续回放；不能把这个投影复制给下一盒。
    """
    has_history = bool(problem.initial_committed_process_moves)
    historical = (
        dict(problem.initial_process_counter_baseline or {})
        if has_history or problem.initial_process_counter_baseline is not None
        else seed_process_counters(problem)
    )
    result = dict(problem.initial_process_visits)

    history = {int(move.get("MoveID") or 0): move
               for move in problem.initial_committed_process_moves}
    for move in sorted(history.values(), key=lambda row: (
        float(row.get("EndTime") or row.get("StartTime") or 0),
        int(row.get("MoveID") or 0),
    )):
        if int(move.get("MoveType", -1)) != PROCESS_MOVE:
            continue
        station = str(move.get("ModuleName") or move.get("Station") or "")
        chamber = problem.chambers.get(station)
        if not chamber or "process" not in chamber.type.casefold():
            continue
        raw_names = move.get("PJobName") or []
        names = [raw_names] if isinstance(raw_names, str) else raw_names
        clean = str(move.get("CleanTaskName") or "")
        for pjob in names:
            key = counter_key(problem, station, str(pjob))
            if isinstance(key, str) and key in result:
                # 双腔仍以物理快照为准，不改变本次单腔修正之外的计数路径。
                continue
            if clean:
                if "wac" in clean.casefold() and not move.get("MatIDList"):
                    historical[key] = 0
            elif move.get("MatIDList"):
                historical[key] = historical.get(key, 0) + 1
    # 历史保存各 PJob 独立周期，不能被快照里最后一个 PJob 的投影覆盖。
    result.update(historical)
    pair_representative = {str(mid): str(root) for root, members in ((problem.dual_view or {}).get("pair_members") or {}).items()
                           for mid in members}
    deducted_visits: set[tuple[object, str]] = set()
    for station_name, station in state.stations.items():
        for slot in station.slots.values():
            if slot.material is None or slot.phase is not SlotPhase.COMPLETED:
                continue
            key = counter_key(problem, station_name, slot.material.pjob_name)
            if key in result:
                # 快照在加工完成时已经累计，Machine 则在离腔时累计。双腔
                # 的两个物理槽属于同一次逻辑访问，必须按 pair 去重后只扣一次。
                mid = str(slot.material.material_id)
                deduction = key, pair_representative.get(mid, mid)
                if deduction in deducted_visits:
                    continue
                deducted_visits.add(deduction)
                result[key] = max(0, result[key] - 1)
    return result


class MachineCleaning:
    """PJob/Dummy 准入和逐腔访问计数、Pre/Post/WAC 清洁义务。"""

    def _refresh_job_constraints(self) -> None:
        """重建当前问题的发片偏序和各 PJob/PM 剩余加工次数。"""
        self._action_budget = ActionBudgetShield(self.task)
        self._release_predecessors = release_predecessors(self.task.wafers, pre_clean=self.task.pre_clean,
                                                          post_clean=self.task.post_clean, dummy_wac=self.task.dummy_wac)
        remaining = self._remaining_process_visits = Counter()
        self._remaining_pjob_process_visits = Counter()
        remaining_dummy = self._remaining_dummy_process_visits = Counter()
        first_job, first_box, priority = {}, {}, {}
        jobs_by_chamber = defaultdict(set)
        for wafer in self.task.wafers:
            job, box, wid = wafer.pjob_name, wafer.cjob_id, int(wafer.wid)
            first_job[job] = min(first_job.get(job, wid), wid)
            first_box[box] = min(first_box.get(box, wid), wid)
            priority[job] = box, int(wafer.pjob_priority)
            for stage in wafer.stages:
                if stage.stage_type != "process":
                    continue
                chamber = str(stage.chamber)
                remaining[job, chamber] += 1
                if stage.dummy_owner:
                    remaining_dummy[stage.dummy_owner, chamber] += 1
                else:
                    self._remaining_pjob_process_visits[job] += 1
                    jobs_by_chamber[chamber].add(job)
        self._process_job_predecessors = {}
        def job_order(job):
            box, rank = priority[job]
            return first_box[box], rank, first_job[job], job
        for chamber, jobs in jobs_by_chamber.items():
            ordered = sorted(jobs, key=job_order)
            for previous, current in zip(ordered, ordered[1:]):
                if (_matching_specs(self.task.post_clean, previous, chamber)
                        or _matching_specs(self.task.pre_clean, current, chamber)
                        or (current, chamber) in remaining_dummy):
                    self._process_job_predecessors[current, chamber] = previous

    def _release_is_blocked(self, current: Wafer) -> bool:
        """检查跨趟 Dummy、未完工 CJob 及源端发片前驱。"""
        material = self.state.located(current.mat_id)
        index = self._stage_index(current, material) if material is not None else -1
        upcoming = next((s for s in current.stages[index + 1:] if s.stage_type == "process"), None)
        if upcoming and upcoming.dummy_owner and not getattr(self, "_allow_dummy_owner_preload", False):
            previous = next((s.dummy_owner for s in reversed(current.stages[:index])
                             if s.dummy_owner and (s.stage_type == "process" or s.completed_process)), "")
            if (previous and previous != upcoming.dummy_owner
                    and self._remaining_process_visits.get((previous, str(upcoming.chamber)), 0) > 0):
                return True
        if current.dispatch_after:
            for other in self.task.wafers:
                if other.cjob_id in current.dispatch_after:
                    material = self.state.located(other.mat_id)
                    if material is not None and self._stage_index(other, material) < len(other.stages) - 1:
                        return True
        for wid in self._release_predecessors.get(int(current.wid), ()):
            previous = self._wafer_by_id.get(int(wid))
            if previous and not previous.already_released:
                material = self.state.located(previous.mat_id)
                if material is not None and self._stage_index(previous, material) < 1:
                    return True
        return False


    def _pre_clean_required(self, pjob_name: str, station_name: str) -> bool:
        """判断所属 PJob 首片进入指定 PM 前是否仍欠 PreClean。"""
        key = (pjob_name, station_name)
        return (
            key not in self._pre_cleaned
            and bool(_matching_specs(self.task.pre_clean, pjob_name, station_name))
        )


    def _fixed_process_destination_required(self, wafer: Wafer, stage: Stage) -> bool:
        """判断清洁边界是否要求沿解析阶段固定的 PM 分配执行。"""
        chamber = str(stage.chamber)
        product_pjob = stage.dummy_owner or wafer.pjob_name
        return (int(stage.clean_trigger) > 0 and float(stage.clean_time) >= 0
                or any(_matching_specs(specs, product_pjob, chamber)
                       for specs in (self.task.pre_clean, self.task.post_clean, self.task.dummy_wac, self.task.dummy_clean)))


    def _uses_per_pm_job_boundary(self) -> bool:
        """是否按当前 PM 的剩余访问交接 Job，而不是要求前序 Job 全机排空。

        双腔宏循环与单片循环的线性空腔清洁交接都只看当前 PM：后一 Job 可以
        先停在 LoadLock，当前 PM 的尾片离腔并完成 Pre/Post 后再进片。不能把
        ``dual_macro_cycles`` 写回 Problem，否则一把锁会同时放两个循环单元。
        """
        return bool(
            getattr(self.task, "dual_macro_cycles", False)
            or getattr(self, "_allow_linear_clean_handoff", False)
        )


    def _schedule_action_pre_clean(self, action: RobotAction) -> Optional[float]:
        """在选中的 PJob 首片进入 PM 前即时插入其 PreClean。"""
        wafer = self._wafer_by_material[action.material_ids[0]]
        destination = str(action.destination_station)
        next_stage_index = int(action.stage_index) + 1
        if (
            next_stage_index >= len(wafer.stages)
            or wafer.stages[next_stage_index].stage_type != "process"
            or not self._pre_clean_required(wafer.pjob_name, destination)
        ):
            return None
        if action.transfer_kind == "clean_swap":
            self._pre_cleaned.add((wafer.pjob_name, destination))
            return None
        return self._schedule_pre_clean(wafer.pjob_name, destination)

    def _schedule_pre_clean(self, owner, station):
        end = self._schedule_specs(self.task.pre_clean, owner, station, "PreClean")
        if end is not None:
            self._pre_cleaned.add((owner, station))
        return end

    def _schedule_specs(self, specs, owner, station, default_task):
        end = None
        for clean in _matching_specs(specs, owner, station):
            end = self._schedule_empty_clean(station, float(clean.time), recipe=str(clean.recipe or ""),
                                             clean_task_name=str(clean.task or default_task), pjob_name=owner)
        return end

    def _schedule_stage_wac(self, stage, owner, station):
        return self._schedule_empty_clean(station, float(stage.clean_time), recipe=str(stage.clean_recipe or ""),
                                          clean_task_name=str(stage.clean_task or "WacClean"), pjob_name=owner)

    def _schedule_empty_clean(
        self,
        station_name: str,
        duration: float,
        *,
        recipe: str = "",
        clean_task_name: str = "",
        pjob_name: str = "",
    ) -> Optional[float]:
        """在指定站点按模块最早使能时刻追加无片清洁并返回结束时刻。

        清洁不依赖来访机器人，从本代起点、门、传输与目标空槽释放时刻的
        最大值启动，可与机器人转位、取放并行。零时长仍生成瞬时动作，
        保留任务名和 PJob 归属，不额外增加清洁时长。
        """
        station = self.state.stations.get(station_name)
        if station is None or duration < 0:
            return None
        empty_slot = next(((i, slot) for i, slot in sorted(station.slots.items()) if slot.material is None), None)
        if empty_slot is None:
            return None
        slot_id, slot = empty_slot
        start = max(self.current_time, station.door_busy_until, station.transfer_busy_until, slot.busy_until)
        end = start + float(duration)
        self._moves.append(dict(MoveType=PROCESS_MOVE, MoveID=self._next_move_id, StartTime=start, EndTime=end,
                                **cleaning_fields(station_name, slot_id, recipe, clean_task_name, pjob_name)))
        self._next_move_id += 1
        slot.phase = SlotPhase.CLEANED
        slot.busy_until = end
        slot.busy_action = ""
        return end


    def _schedule_snapshot_periodic_cleans(self) -> None:
        """为空 PM 补排快照计数已到期、但尚未出现在历史中的 WAC。"""
        for wafer in self.task.wafers:
            for stage in wafer.process_stages:
                if stage.dummy_owner or stage.clean_trigger <= 0 or stage.clean_time < 0:
                    continue
                for name in stage.stations:
                    key = counter_key(self.task, name, wafer.pjob_name)
                    if self._process_visits.get(key, 0) < stage.clean_trigger:
                        continue
                    station = self.state.stations.get(name)
                    if station is None or station.occupied_count:
                        continue
                    if station.door is DoorState.OPEN and not is_doorless_station(name):
                        robot = stage.in_robot or stage.out_robot
                        duration = self._durations.door(robot, name, "place_complete_time") if robot else 0.0
                        self._close_station(station, duration, [], PJobName=[wafer.pjob_name])
                    if self._schedule_stage_wac(stage, wafer.pjob_name, name) is not None:
                        self._process_visits[key] = 0

    def _restore_clean_history(self) -> None:
        """恢复已离腔尾片在重算中被取消的 PostClean，不重放已提交清洁。

        从任务累计的 Process 历史恢复已完成的 Pre/Post。
        仅对最后归属仍为旧 PJob 的空、关门 PM 补排，且该 PJob 在本腔已无
        剩余加工。资源日历保留运行中 WAC 的结束时刻，保证 WAC→Post→Pre。
        尚有产品、未使用过的腔以及已有 Post 完成证据均不产生新清洁。
        """
        history = self.task.initial_committed_process_moves
        visited: set[tuple[str, str]] = set()
        latest: dict[str, tuple[float, int, str]] = {}
        for move in history:
            if int(move.get("MoveType", -1)) != PROCESS_MOVE:
                continue
            station_name = str(move.get("ModuleName") or move.get("Station") or "")
            owners = move.get("PJobName") or []
            owner = str(owners if isinstance(owners, str) else next(iter(owners), ""))
            if station_name not in self.state.stations:
                continue
            task = move.get("CleanTaskName")
            if task:
                recipe = str(move.get("RecipeName") or move.get("ProcessRecipe") or "")
                for specs, default, ledger in ((self.task.pre_clean, "PreClean", self._pre_cleaned),
                                               (self.task.post_clean, "PostClean", self._post_cleaned)):
                    if any(str(task) == str(spec.task or default) or recipe and recipe == str(spec.recipe or "")
                           for spec in _matching_specs(specs, owner, station_name)):
                        ledger.add((owner, station_name))
            if not owner:
                continue
            if move.get("MatIDList") and not move.get("CleanTaskName"):
                visited.add((owner, station_name))
            event = (float(move.get("EndTime") or 0), int(move.get("MoveID") or 0), owner)
            if station_name not in latest or event[:2] > latest[station_name][:2]:
                latest[station_name] = event

        self._schedule_snapshot_periodic_cleans()
        for station_name, (_, _, owner) in sorted(latest.items()):
            key = (owner, station_name)
            station = self.state.stations[station_name]
            if (key not in visited or key in self._post_cleaned
                    or self._remaining_process_visits.get(key, 0)
                    or station.occupied_count
                    or (station.door is not DoorState.CLOSED and not is_doorless_station(station_name))):
                continue
            if _matching_specs(self.task.post_clean, owner, station_name):
                self._schedule_specs(self.task.post_clean, owner, station_name, "PostClean")
                self._post_cleaned.add(key)


    def _periodic_clean_due_stage(
        self,
        material: MaterialState,
        station_name: str,
    ) -> Optional[Stage]:
        """返回物料离开指定 PM 时即将触发的周期清洁工序。"""
        wafer = self._wafer_by_material.get(material.material_id)
        if wafer is None:
            return None
        stage_index = self._stage_index(wafer, material, station_name)
        if stage_index >= len(wafer.stages):
            return None
        stage = wafer.stages[stage_index]
        if (
            (stage.stage_type != "process" and not stage.completed_process)
            or float(stage.clean_time) < 0
            or int(stage.clean_trigger) <= 0
        ):
            return None
        next_visits = self._process_visits.get(counter_key(self.task, station_name, wafer.pjob_name), 0) + 1
        return stage if next_visits >= int(stage.clean_trigger) else None


    def _schedule_departure_cleaning(
        self,
        wafer: Wafer,
        stage_index: int,
        station_name: Optional[str],
        *,
        empty_clean_already_scheduled: bool = False,
    ) -> None:
        """记录离腔，并追加尚未嵌入组合动作的 Wac、PostClean。"""
        if not station_name or stage_index >= len(wafer.stages):
            return
        stage = wafer.stages[stage_index]
        if stage.dummy_owner and not empty_clean_already_scheduled:
            self._schedule_specs(self.task.dummy_wac, stage.dummy_owner, station_name, "WacClean")
        if stage.stage_type != "process" and not stage.completed_process:
            return
        key = counter_key(self.task, station_name, wafer.pjob_name)
        visits = self._process_visits.get(key, 0) + 1
        self._process_visits[key] = visits
        if float(stage.clean_time) >= 0 and 0 < int(stage.clean_trigger) <= visits:
            if not empty_clean_already_scheduled:
                self._schedule_stage_wac(stage, wafer.pjob_name, station_name)
            self._process_visits[key] = 0

        remaining_key = wafer.pjob_name, station_name
        if not stage.completed_process:
            def departed(counts, key):
                counts[key] = max(0, counts.get(key, 1) - 1)
            departed(self._remaining_process_visits, remaining_key)
            if stage.dummy_owner:
                departed(self._remaining_dummy_process_visits, (stage.dummy_owner, station_name))
            else:
                departed(self._remaining_pjob_process_visits, wafer.pjob_name)
        remaining = self._remaining_process_visits.get(remaining_key, 0)
        if remaining != 0 or remaining_key in self._post_cleaned:
            return
        if not empty_clean_already_scheduled:
            self._schedule_specs(self.task.post_clean, wafer.pjob_name, station_name, "PostClean")
        self._post_cleaned.add(remaining_key)
        self._schedule_successor_pre_clean(wafer.pjob_name, station_name)


    def _schedule_successor_pre_clean(self, completed_pjob_name: str, station_name: str) -> None:
        """本 PM 完成前序 PJob 后立即执行后继 PreClean。

        PJob 的加工准入仍由全批边界控制；这里只把属于当前空腔的清洗提前，
        使它与前序 PJob 在其它并行 PM 的尾片加工重叠。方法会记录已完成状态，
        后继产品真正进腔时不会重复清洗。
        """
        successor = min((job for (job, pm), previous in self._process_job_predecessors.items()
                         if pm == station_name and previous == completed_pjob_name
                         and (job, pm) not in self._pre_cleaned), default=None)
        if successor is None:
            return
        specs = _matching_specs(self.task.pre_clean, successor, station_name)
        if not specs:
            return
        # 只有单工序并行产品才能在上一批尾片加工期间提前清洁。
        stages = []
        for wafer in self.task.wafers:
            if wafer.pjob_name == successor:
                visits = wafer.process_stages
                if len(visits) != 1 or any(s.dummy_owner for s in wafer.stages):
                    return
                stages.extend(visits)
        if (len({str(stage.chamber) for stage in stages}) >= 2
                and min(float(stage.proc) for stage in stages) > sum(float(spec.time) for spec in specs)):
            self._schedule_pre_clean(successor, station_name)


    def _schedule_swap_cleaning(self, action: RobotAction) -> None:
        if action.transfer_kind in {"swap", "clean_swap"}:
            outgoing = self.state.Materials[action.material_ids[1]]
            wafer = self._wafer_by_material[outgoing.material_id]
            index = self._stage_index(wafer, outgoing, action.destination_station)
            self._schedule_departure_cleaning(wafer, index, action.destination_station,
                                             empty_clean_already_scheduled=action.transfer_kind == "clean_swap")
