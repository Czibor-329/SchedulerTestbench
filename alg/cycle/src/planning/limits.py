"""Cycle 时间上限的必要动作下界检查。

按物料的真实 Route、Robot 和时长计算乐观下界，忽略资源竞争、清洁等待、
目标开门及中间压力服务；连该下界也超过上限时，任何搬运次序都不可行。
这里只提供不可行证明，不把“未发现矛盾”视为模板已支持有限时间约束。
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional
from src.model import Durations, Problem
from src.protocol import TIME_TOLERANCE


# 标准 Robot PrepTransTime 中，1 表示带片搬运。
LOADED_TRANSFER_TYPE = 1


@dataclass(frozen=True)
class TimingLimitViolation:
    """保存不可行时间上限及不包含竞争等待的必要动作证据。"""

    reason: str
    material: object
    step_id: int
    station: str
    limit: float
    minimum: float

    @property
    def detail(self) -> str:
        """生成可供平台直接展示的约束与物理下界说明。"""
        boundary = "完全离腔" if self.reason == "residency-infeasible" else "下一工艺开始"
        return (f"晶圆 {self.material} 工步 {self.step_id}（{self.station}）要求加工结束至"
                f"{boundary}不超过 {self.limit:.3f}s；必要动作的乐观下界为 "
                f"{self.minimum:.3f}s，原设备时长和约束下不存在可行排程。")


def find_impossible_time_limit(problem: Problem) -> Optional[TimingLimitViolation]:
    """检查全部物料，返回首个已证明不可行的上限；其余返回 None。

    residency 计至 Pick 结束，Q-time 计至下一道 Process 开始。候选腔和
    逐腔上限分别保留，只有所有 Route 授权选项均超限才拒绝；不修改输入。
    """
    durations = Durations(problem)
    # 产品证明优先，避免用跨 PJob 的复用 Dummy 路线解释产品时间上限。
    for wafer in sorted(problem.wafers, key=lambda item: item.is_dummy):
        for index, stage in enumerate(wafer.stages):
            if stage.stage_type != "process" or index >= len(wafer.transports):
                continue
            sources = stage.stations
            robot = wafer.transports[index]
            departures = {station: durations.door(robot, station, "pick_prepare_time") + durations.handling(robot, station, pick=True)
                          for station in sources}
            residency = {station: float(stage.residency_by_chamber.get(station, stage.residency))
                         for station in sources}
            if all(residency[station] >= 0 and duration > residency[station] + TIME_TOLERANCE
                   for station, duration in departures.items()):
                station = min(sources, key=lambda name: departures[name] - residency[name])
                return TimingLimitViolation("residency-infeasible", wafer.mat_id, stage.step_id,
                                            station, residency[station], departures[station])
            next_process = next((position for position in range(index + 1, len(wafer.stages))
                                 if wafer.stages[position].stage_type == "process"), None)
            qtimes = {station: float(stage.qtime_by_chamber.get(station, stage.qtime)) for station in sources}
            if next_process is None or any(limit < 0 for limit in qtimes.values()):
                continue
            # 每个起点独立保留自己的上限，候选之间只选合法最短物料路径。
            gaps = {}
            for source in sources:
                states = {source: departures[source]}
                for position in range(index + 1, next_process + 1):
                    target = wafer.stages[position]
                    robot = wafer.transports[position - 1]
                    following_states = {}
                    for station in target.stations:
                        duration = min(elapsed + durations.move(robot, previous, station, LOADED_TRANSFER_TYPE)
                                       for previous, elapsed in states.items())
                        duration += durations.handling(robot, station, pick=False) + durations.door(robot, station, "place_complete_time")
                        if position < next_process:
                            consumer = wafer.transports[position]
                            duration += durations.door(consumer, station, "pick_prepare_time") + durations.handling(consumer, station, pick=True)
                        following_states[station] = duration
                    states = following_states
                gaps[source] = min(states.values())
            if all(gap > qtimes[station] + TIME_TOLERANCE for station, gap in gaps.items()):
                station = min(sources, key=lambda name: gaps[name] - qtimes[name])
                return TimingLimitViolation("qtime-infeasible", wafer.mat_id, stage.step_id,
                                            station, qtimes[station], gaps[station])
    return None
