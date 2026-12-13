"""Robot 可达性、路线下标、重入定时与局部等待环约束。

由 Machine 组合，共享同一状态；本模块不维护第二份物理占用。
"""
from __future__ import annotations
from typing import Any, Optional
from src.model import Stage, Wafer
from src.machine.state import LoadLockState, MaterialState, SlotPhase
from src.protocol import FIRST_SLOT_ID, TIME_TOLERANCE


class MachineRouting:
    """Robot 可达性、路线下标、重入定时与局部等待环约束。"""


    @staticmethod
    def _stage_index(wafer: Wafer, material: MaterialState, location: Optional[str] = None) -> int:
        """由标准 Route StepID 或物理位置确定物料当前内部工序。

        ``Wafer.stages`` 只保留 Station Step，现场 Move/重算状态却使用包含
        Robot Step 的标准 Route StepID。尤其是 PM 出片后暂存在 VTR 时，必须
        先把该 Robot Step 映射回对应的源 Station stage；不能把 VTR 当作
        ``Wafer.stages`` 中必然存在的站点。
        """
        if isinstance(material.StageIndex, int) and 0 <= material.StageIndex < len(wafer.stages):
            return material.StageIndex
        if location is None:
            location = material.CurrentModuleName
        # 正式 StepID 与压缩 stage 分开保存，数字相同也不能直接作为列表下标。
        route_step = material.StepID if material.StageIndex is None else material.StageIndex
        if isinstance(route_step, int):
            for index, transport_step_id in enumerate(wafer.transport_step_ids[:len(wafer.stages)]):
                if int(transport_step_id) == route_step:
                    return index
            for index, stage in enumerate(wafer.stages):
                if stage.step_id == route_step and stage.accepts(location):
                    return index
        matches = [i for i, stage in enumerate(wafer.stages) if stage.accepts(location)]
        if not matches:
            raise ValueError(f"MatID={wafer.mat_id} 的当前位置 {location} 不在 Route 中")
        return max(matches)


    def _reentrant_staging_ready_time(
        self,
        wafer: Wafer,
        following: Stage,
        entry_station: str,
    ) -> float:
        """返回重入新片应在入口 LoadLock 完成抽真空的 JIT 时刻。"""
        flow = self._reentrant_route_flows.get(wafer.route_name)
        if (
            flow is None
            or following.stage_type != "loadlock"
            or following.ll_type != "entry"
        ):
            return self.current_time
        process_index = flow.entry_stage_index + 1
        if process_index >= len(wafer.stages):
            return self.current_time
        process_stage = wafer.stages[process_index]
        if process_stage.stage_type != "process" or not process_stage.in_robot:
            return self.current_time

        robot_name = process_stage.in_robot
        ready_targets: list[float] = []
        for station_name in process_stage.stations:
            station = self.state.stations.get(str(station_name))
            if station is None:
                continue
            slot_ready = max((slot.busy_until for slot in station.slots.values()), default=self.current_time)
            station_ready = max(station.ready_at, slot_ready)
            transfer = self._durations.pick(robot_name, entry_station)
            transfer += self._durations.move(robot_name, entry_station, str(station_name), 1)
            transfer += self._durations.place(robot_name, str(station_name))
            ready_targets.append(station_ready - transfer - float(flow.process_capacity) * float(process_stage.proc))
        return max(self.current_time, min(ready_targets, default=self.current_time))


    def _loadlock_exchange_partner(
        self,
        *,
        wafer: Wafer,
        stage_index: int,
        robot_name: str,
        destination: Any,
        destination_slot: int,
    ) -> Optional[tuple[int, MaterialState]]:
        """寻找可在同一次 LoadLock 开门内反向取出的晶圆。

        交换的主晶圆先放入空逻辑槽，反向晶圆再由同一只已经空出的手取走，
        因此单臂 Robot 也能执行。两片晶圆必须位于相反的 LoadLock 方向，
        且反向晶圆的下一跳确实由当前 Robot 搬运。
        """
        following = wafer.stages[stage_index + 1]
        if (
            not isinstance(destination, LoadLockState)
            or following.stage_type != "loadlock"
            or following.ll_type not in {"entry", "exit"}
        ):
            return None
        opposite_direction = "exit" if following.ll_type == "entry" else "entry"
        for slot_id, slot in sorted(destination.slots.items()):
            partner = slot.material
            if (
                slot_id == destination_slot
                or partner is None
                or partner.material_id == wafer.mat_id
                or slot.phase is not SlotPhase.COMPLETED
            ):
                continue
            partner_wafer = self._wafer_by_material.get(partner.material_id)
            if partner_wafer is None:
                continue
            partner_stage_index = self._stage_index(partner_wafer, partner, destination.name)
            if partner_stage_index >= len(partner_wafer.transports):
                continue
            partner_stage = partner_wafer.stages[partner_stage_index]
            if (
                # 重算把完成压力服务的首站裁成 source，entry/exit 仍保留。
                partner_stage.stage_type in {"loadlock", "source"}
                and partner_stage.ll_type == opposite_direction
                and str(partner_wafer.transports[partner_stage_index]) == robot_name
            ):
                return slot_id, partner
        return None


    def _next_transfer_target_blocked(self, material, incoming):
        """单臂跨槽交换后，换出片必须有可用落点且不能新增等待环。"""
        wafer = self._wafer_by_material[material.material_id]
        index = self._stage_index(wafer, material)
        if index + 1 == len(wafer.stages):
            return False
        following = wafer.stages[index + 1]
        slot_id = int(following.slot) + FIRST_SLOT_ID
        robot = self.state.resolve_robot(wafer.transports[index]) if index < len(wafer.transports) else None
        can_swap = following.stage_type == "process" and robot and robot.can_swap and len(robot.hands) > 1
        for name in self._path_stage_destinations(wafer, following):
            station = self.state.stations.get(name)
            if station is None or slot_id not in station.slots or station.cleaning_until > self.current_time + TIME_TOLERANCE:
                continue
            occupant = station.slots[slot_id].material
            if occupant is not None and occupant is not incoming:
                continue
            if can_swap or not self._transfer_creates_wait_cycle(wafer, index, material, incoming, (name, slot_id)):
                return False
        return True

    def _single_arm_entry_wip_limit_reached(self, wafer: Wafer, stage_index: int) -> bool:
        """判断单臂真空区是否已达到当前 Route 的安全在制品上限。

        上限取入口 LoadLock 到对应出口 LoadLock 之间可用内部设备槽位数。
        已进入入口层、位于内部设备或由下游 Robot 持有的晶圆都计入 WIP。
        双臂下游 Robot 可以通过原子换片解环，不应用此保守入口约束。
        """
        entry_index = stage_index + 1
        if entry_index >= min(len(wafer.stages), len(wafer.transports)):
            return False
        downstream = self.state.resolve_robot(str(wafer.transports[entry_index]))
        if downstream is None or len(downstream.hands) != 1:
            return False

        internal = set()
        reentrant = False
        for stage in wafer.stages[entry_index + 1:]:
            if stage.stage_type == "loadlock":
                if stage.ll_type == "exit":
                    break
                continue
            names = {str(pm) for pm in stage.stations} & self.state.stations.keys()
            reentrant |= bool(internal & names)
            internal.update(names)
        else:
            return False
        internal_capacity = sum(len(self.state.stations[pm].slots) for pm in internal)
        if not reentrant or not internal_capacity:
            return False

        active_wip = 0
        for material in self.state.Materials.values():
            location = material.CurrentModuleName
            active = self._wafer_by_material.get(material.material_id)
            if active is None or (location not in self.state.robots and location not in self.state.stations):
                continue
            index = self._stage_index(active, material, location)
            if index >= len(active.stages):
                continue
            stage = active.stages[index]
            if location in internal and index + 1 < len(active.stages):
                target = active.stages[index + 1]
                if target.stage_type == "loadlock" and target.ll_type == "exit":
                    return False
            if location in internal or location == downstream.name or (stage.stage_type == "loadlock" and stage.ll_type == "entry"):
                active_wip += 1
        return active_wip >= internal_capacity


    def _transfer_creates_wait_cycle(self, wafer, stage_index, material, incoming, destination_node):
        """在换片后的占用上检查新目标是否能沿等待边回到自身。"""
        if stage_index + 2 >= len(wafer.stages):
            return False
        occupants = {(m.CurrentModuleName, m.SlotID): m for m in self.state.Materials.values()
                     if m is not material and m is not incoming and m.CurrentModuleName in self.state.stations}
        occupants[destination_node] = material

        def next_slots(current, index):
            stage = current.stages[index + 1]
            return [(name, int(stage.slot) + FIRST_SLOT_ID) for name in self._path_stage_destinations(current, stage)]

        def needs_pressure_check(current, index):
            following = current.stages[index + 1]
            if following.stage_type != "loadlock" or float(following.proc) <= TIME_TOLERANCE or index >= len(current.transports):
                return False
            robot = self.state.resolve_robot(str(current.transports[index]))
            return robot is not None and len(robot.hands) == 1

        if (not needs_pressure_check(wafer, stage_index + 1)
                and any(slot not in occupants for slot in next_slots(wafer, stage_index + 1))):
            return False
        wait_edges = {}
        pressure_waits = {}
        for node, occupant in occupants.items():
            current = self._wafer_by_material.get(occupant.material_id)
            if current is None:
                continue
            index = stage_index + 1 if occupant.material_id == material.material_id else self._stage_index(current, occupant, node[0])
            if index + 1 >= len(current.stages):
                continue
            targets = next_slots(current, index)
            if targets and all(target in occupants for target in targets):
                wait_edges[node] = set(targets)
            elif needs_pressure_check(current, index):
                pressure_waits[node] = targets

        # 单臂无法对仍被阻塞的另一层切压。若另一层正在等当前槽，可由换片解开。
        while pressure_waits:
            previous_count = len(wait_edges)
            for node, targets in list(pressure_waits.items()):
                blockers = set()
                for target in targets:
                    if target in occupants:
                        blockers.add(target)
                        continue
                    if not isinstance(self.state.stations.get(target[0]), LoadLockState):
                        break
                    other = {slot for slot, edges in wait_edges.items() if slot[0] == target[0] and node not in edges}
                    if not other:
                        break
                    blockers.update(other)
                else:
                    if blockers:
                        wait_edges[node] = blockers
                        del pressure_waits[node]
            if len(wait_edges) == previous_count:
                break

        pending = list(wait_edges.get(destination_node, ()))
        visited = set()
        while pending:
            node = pending.pop()
            if node == destination_node:
                return True
            if node in visited:
                continue
            visited.add(node)
            pending.extend(wait_edges.get(node, ()))
        return False
