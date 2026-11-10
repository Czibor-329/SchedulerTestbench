"""WAC 研究页的有界查询与结果装配，不读取公司设备或运行生产调度。

对同一整数计时比较 1、2、3 个同质单槽 PM；纯数学核拥有固定动作词求解，
本模块拥有请求范围、只读缓存及前端证据筛选。仅支持零门、无限供收边界的
单个长 PJob，暂不把 Pre/Post 或有限 25 片 Job 自动转换为 WAC。
"""

from copy import deepcopy
from functools import lru_cache
from threading import Lock
from time import perf_counter
from typing import Mapping, Sequence

from app.backend.theory_capacity.vacuum_cleaning_model import Parameters, enumerate_candidates


PARAMETER_LIMITS = {
    "processing": (20, 0, 3600),
    "cleaning": (120, 0, 3600),
    "threshold": (2, 1, 25),
    "handling": (5, 1, 60),
    "travel": (2, 0, 60),
}
MAXIMUM_CACHED_QUERIES = 24
_calculation_lock = Lock()


def _parse_parameters(query: Mapping[str, Sequence[str]]) -> dict[str, int]:
    """解析一次查询的非负整数，拒绝重复键、未知模式、缺失值与超范围参数。"""
    if set(query) - set(PARAMETER_LIMITS):
        raise ValueError("研究页仅接受 processing、cleaning、threshold、handling、travel 参数")
    result = {}
    for name, (default, minimum, maximum) in PARAMETER_LIMITS.items():
        raw = query.get(name, [str(default)])
        if len(raw) != 1 or not isinstance(raw[0], str) or not raw[0].isascii() or not raw[0].isdigit():
            raise ValueError(f"{name} 必须是一个整数")
        if len(raw[0]) > 8:
            raise ValueError(f"{name} 超出研究范围 {minimum}–{maximum}")
        value = int(raw[0])
        if not minimum <= value <= maximum:
            raise ValueError(f"{name} 超出研究范围 {minimum}–{maximum}")
        result[name] = value
    return result


@lru_cache(maxsize=MAXIMUM_CACHED_QUERIES)
def _calculate_comparison(processing: int, cleaning: int, threshold: int, handling: int, travel: int) -> dict:
    """完整求解三种腔数，保留最佳与基线的完整见证；缓存不持有工作区数据。"""
    started = perf_counter()
    rows = []
    for chambers in (1, 2, 3):
        # 小阈值允许部分 PM 跳过补片；大阈值保留全 PM 到期跳过族以限制周期长度。
        masks = list(range(1, 1 << chambers)) if threshold <= 5 else [(1 << chambers) - 1]
        report = enumerate_candidates(Parameters(m=chambers, p=processing, C=cleaning,
                                                K=threshold, a=handling, d=travel), skip_masks=masks)
        candidates = {candidate["id"]: candidate for candidate in report["candidates"]}
        rows.append({
            "chambers": chambers,
            "modelScope": report["scope"],
            "baselineWph": report["baselineWph"],
            "bestWph": report["bestWph"],
            "resourceUpperWph": report["resourceUpperWph"],
            "improvementPercent": report["improvementPercent"],
            "enumeration": report["enumeration"],
            "best": candidates[report["bestId"]],
            "baseline": candidates[report["baselineId"]],
        })
    return {"rows": rows, "computeSeconds": perf_counter() - started}


def read_vacuum_cleaning_study(query: Mapping[str, Sequence[str]]) -> dict:
    """返回一次可审计的受限策略族比较；同类请求串行求解，避免重复争抢 CPU。

    query 为 HTTP parse_qs 的结果。输出包含候选范围、精确周期证书与轨迹验证；
    返回副本，调用者修改响应不会污染缓存。参数或求解范围不支持时抛 ValueError。
    """
    started = perf_counter()
    parameters = _parse_parameters(query)
    with _calculation_lock:
        comparison = deepcopy(_calculate_comparison(**parameters))
    return {
        "ok": True,
        "parameters": parameters,
        "scope": [
            "单个长 PJob、每个 PM 独立计数、每片增量为 1，只有 WAC 重置计数。",
            "一台双臂机械手、同质并行单槽腔、零门；B 始终可供片和接收成品。",
            "普通前向交换；清洁附近允许跳过本轮补片并局部插入补回，产品不超片。",
            "精确求解列出的固定动作词，只保证显式候选族内最优，不是任意调度全局最优。",
            "首个 PM 清洁相位固定为 0；K 大于 5 时只使用明确列出的代表相位。",
            "K 不超过 5 时还比较部分 PM 跳过补片的固定掩码，仅采用全零初始相位；更大 K 仅比较全 PM 到期跳过族。",
            "验证覆盖周期状态复位；全部候选从空机启动的可达性尚未证明。",
            "资源上界忽略转位；研究结果不是含真空锁、大气机械手与门动作的 R3 整机产能。",
        ],
        **comparison,
        "elapsedSeconds": perf_counter() - started,
    }
