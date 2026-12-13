"""Cycle 依赖模板的本地表、输入指纹与受限数据编码。

表只缓存可再生数据，位于算法 .tmp 中，不保存设备主数据。完整 Problem、
现场、配置和源码摘要共同隔离语义；不从缓存导入代码或反序列化 pickle。
SQLite 事务保证并发读写完整性，容量达到上限时淘汰旧模板。格式升级使用
独立版本文件，保留旧文件可恢复；不存在将较新格式降级读取的路径。
"""
from __future__ import annotations
from copy import deepcopy
from dataclasses import is_dataclass
from graphlib import TopologicalSorter
import math
import sqlite3
from time import perf_counter
import zlib
from src.machine.engine import result_from_moves
from collections.abc import Mapping
from contextlib import closing
from dataclasses import fields
from enum import Enum
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import time


TABLE_SCHEMA_VERSION = 3
MAX_TABLE_BYTES = 128 * 1024 * 1024
MAX_TABLE_ENTRIES = 256
DATABASE_TIMEOUT_SECONDS = 0.2
ALGORITHM_ROOT = Path(__file__).resolve().parents[2]


def encode(value, *, canonical=False):
    """将领域数据编码成带类型标签的 JSON 值，保留元组键和数值类型。

    未识别的运行时对象拒绝缓存，不使用 repr 作为不完整的语义指纹。
    """
    if value is None or type(value) in (str, int, float, bool):
        return value

    def child(item):
        return encode(item, canonical=canonical)

    if isinstance(value, Enum):
        return ["enum", type(value).__name__, child(value.value)]
    if is_dataclass(value):
        return ["record", type(value).__name__, child(vars(value))]
    if isinstance(value, Mapping):
        pairs = [[child(key), child(item)] for key, item in value.items()]
        if canonical:
            pairs.sort(key=lambda pair: json.dumps(pair[0], ensure_ascii=False))
        return ["map", pairs]
    if isinstance(value, (list, tuple)):
        return ["tuple" if isinstance(value, tuple) else "list", [child(item) for item in value]]
    if isinstance(value, (set, frozenset)):
        return ["set", sorted((child(item) for item in value), key=repr)]
    raise TypeError(f"Move 模板不支持数据类型 {type(value).__name__}")


@lru_cache(maxsize=1)
def _record_types():
    """固定允许恢复的纯数据类；表中的类名不能触发任意模块导入。"""
    from src import model
    from src.planning import flow as plan, topology

    return {name: value for module in (model, plan, topology)
            for name, value in vars(module).items()
            if isinstance(value, type) and is_dataclass(value)}


def decode(value):
    """还原受限 JSON 数据；未知标签、类型或字段均由调用方视为无效缓存。"""
    if not isinstance(value, list):
        return value
    kind, *parts = value
    if kind == "map":
        return {decode(key): decode(item) for key, item in parts[0]}
    if kind in ("list", "tuple", "set"):
        return {"list": list, "tuple": tuple, "set": set}[kind](decode(item) for item in parts[0])
    if kind == "record":
        record = _record_types()[parts[0]]
        attributes = decode(parts[1])
        names = {field.name for field in fields(record) if field.init}
        result = record(**{key: item for key, item in attributes.items() if key in names})
        for key, item in attributes.items():
            if key not in names:
                object.__setattr__(result, key, item)
        return result
    raise ValueError(f"Move 模板含未知数据标签 {kind}")


def data_bytes(value, *, canonical=False):
    """返回稳定 UTF-8 数据，用于输入匹配及输出完整性摘要。"""
    return json.dumps(encode(value, canonical=canonical), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


@lru_cache(maxsize=1)
def source_revision():
    """每个进程启动后计算源码指纹；新部署自动与旧表隔离，无需手工清表。"""
    digest = sha256()
    root = ALGORITHM_ROOT / "src"
    for path in sorted((*root.rglob("*.py"), *root.rglob("*.json"))):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def template_key(problem, initial_state, current_time, configuration):
    """对完整求解输入取指纹；MoveID 作为实例化参数，不参与模板匹配。

    所有时长、现场时间、历史计数、Running Move 和 PJob 身份均参与匹配。
    因此改变工艺时间不会误用旧候选的资源顺序或 JIT 等待。
    """
    from src.machine.state import MachineState

    state = initial_state.to_update() if isinstance(initial_state, MachineState) else initial_state
    signature = TABLE_SCHEMA_VERSION, source_revision(), configuration, problem, state, current_time
    return sha256(data_bytes(signature, canonical=True)).hexdigest()


def table_path():
    """返回可配置的缓存目录，默认位于算法忽略版本控制的 .tmp。"""
    root = os.environ.get("CT_CYCLE_TEMPLATE_DIR")
    directory = Path(root) if root else ALGORITHM_ROOT / ".tmp" / "cycle-templates"
    return directory / f"moves-v{TABLE_SCHEMA_VERSION}.sqlite3"


def read_template(key):
    """读取并校验压缩数据摘要；缺表返回 None，I/O 错误由入口降级。"""
    path = table_path()
    if not path.exists():
        return None
    with closing(sqlite3.connect(path, timeout=DATABASE_TIMEOUT_SECONDS)) as connection:
        row = connection.execute("SELECT digest, payload FROM templates WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    payload = zlib.decompress(row[1])
    if sha256(payload).hexdigest() != row[0]:
        raise ValueError("Move 模板数据摘要不匹配")
    return decode(json.loads(payload))


def write_template(key, value):
    """原子保存可再生模板，并按最早写入时间限制总字节数和记录数。"""
    payload = data_bytes(value)
    compressed = zlib.compress(payload)
    if len(compressed) > MAX_TABLE_BYTES:
        return False
    path = table_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=DATABASE_TIMEOUT_SECONDS)) as connection, connection:
        connection.execute("CREATE TABLE IF NOT EXISTS templates "
                           "(key TEXT PRIMARY KEY, digest TEXT NOT NULL, payload BLOB NOT NULL, created REAL NOT NULL)")
        connection.execute("INSERT OR REPLACE INTO templates VALUES (?, ?, ?, ?)",
                           (key, sha256(payload).hexdigest(), compressed, time.time()))
        rows = connection.execute("SELECT key, length(payload) FROM templates ORDER BY created DESC").fetchall()
        total = 0
        for index, (old_key, size) in enumerate(rows):
            total += size
            if index >= MAX_TABLE_ENTRIES or total > MAX_TABLE_BYTES:
                connection.execute("DELETE FROM templates WHERE key = ?", (old_key,))
    return True


CACHE_ERRORS = (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError, zlib.error)
TIME_TOLERANCE_SECONDS = 1e-6


def compile_template(problem, result, current_time, initial_move_id):
    """只保存原始 Move 和本地依赖边，外部前驱保留原编号。"""
    from src.protocol import assign_move_dependencies

    moves = result.machine_moves or []
    by_id = {move["MoveID"]: move for move in moves}
    if len(by_id) != len(moves):
        raise ValueError("Move 模板存在重复 MoveID")
    dependencies = assign_move_dependencies(deepcopy(moves))
    graph = TopologicalSorter()
    timing = {}
    for move, derived in zip(moves, dependencies):
        mid = move["MoveID"]
        parents = tuple(dict.fromkeys(p for p in (*derived["PreMoveID"], *(move.get("PreMoveID") or ())) if p in by_id))
        graph.add(mid, *parents)
        anchor = max([current_time, *(by_id[p]["EndTime"] for p in parents)])
        timing[mid] = parents, move["StartTime"] - anchor, move["EndTime"] - move["StartTime"]
    order = list(graph.static_order())
    return dict(problem=problem, moves=moves, timing=timing, order=order, initialMoveID=initial_move_id,
                plan=result.cycle_plan, diagnostics=result.cycle_diagnostics, currentTime=current_time,
                actionCount=int(getattr(result.machine, "revision", 0)))


def instantiate_template(template, initial_move_id):
    """沿拓扑序核对依赖定时，再统一平移本地动作编号。"""
    moves = deepcopy(template["moves"])
    by_id = {move["MoveID"]: move for move in moves}
    delta = initial_move_id - template["initialMoveID"]
    for mid in template["order"]:
        parents, lag, duration = template["timing"][mid]
        start = max([template["currentTime"], *(by_id[p]["EndTime"] for p in parents)]) + lag
        row = by_id[mid]
        if not (math.isclose(start, row["StartTime"], rel_tol=0, abs_tol=TIME_TOLERANCE_SECONDS)
                and math.isclose(start + duration, row["EndTime"], rel_tol=0, abs_tol=TIME_TOLERANCE_SECONDS)):
            raise ValueError("Move 模板依赖定时不一致")
        row["MoveID"] = mid + delta
        if "PreMoveID" in row:
            row["PreMoveID"] = [p + delta if p in by_id else p for p in row["PreMoveID"]]
    result = result_from_moves(template["problem"], moves, template["currentTime"])
    result.cycle_plan = template["plan"]
    result.cycle_diagnostics = deepcopy(template["diagnostics"])
    return result


def _restore_domain(target, source):
    """恢复原求解的领域副作用，保留调用者已有的 wafer/stage 对象引用。"""
    if is_dataclass(target) and type(target) is type(source):
        for key, value in vars(source).items():
            previous = getattr(target, key, None)
            if is_dataclass(previous) or (isinstance(previous, list) and isinstance(value, list)):
                _restore_domain(previous, value)
            else:
                setattr(target, key, deepcopy(value))
    elif isinstance(target, list) and isinstance(source, list):
        if len(target) == len(source) and all(is_dataclass(item) for item in target):
            for previous, value in zip(target, source):
                _restore_domain(previous, value)
        else:
            target[:] = deepcopy(source)


def lookup_template(problem, initial_state, current_time, initial_move_id, configuration):
    """返回 (键、命中结果、状态)；坏缓存和不可写目录不会改变原策略的可用性。"""
    started = perf_counter()
    key = None
    try:
        key = template_key(problem, initial_state, current_time, configuration)
        template = read_template(key)
        if template is None:
            return key, None, "miss"
        result = instantiate_template(template, initial_move_id)
        _restore_domain(problem, template["problem"])
        diagnostics = result.cycle_diagnostics
        diagnostics.update({"moveTemplateStatus": "hit", "moveTemplateKey": key,
                            "moveTemplateLookupSeconds": perf_counter() - started,
                            "schedulerBoundary": "src.strategy.cache",
                            "loadLockSelectedPath": "move-template-table", "actionCount": 0,
                            "moveTemplateSavedActionCount": template["actionCount"],
                            "planningRuntimeSeconds": 0.0, "rolloutRuntimeSeconds": 0.0,
                            "cleaningServiceComparisonSeconds": 0.0})
        if diagnostics.get('dedicatedSequenceSearchEnabled'):
            diagnostics['dedicatedSequenceComparisonSeconds'] = 0.0
            diagnostics['dedicatedSequenceCandidateCount'] = 0
        return key, result, "hit"
    except CACHE_ERRORS as error:
        return key, None, "rejected:" + type(error).__name__


def save_template(key, problem, result, current_time, initial_move_id):
    """保存完成推演的最终候选，返回写入状态；缓存写失败不使求解失败。"""
    if key is None:
        return "unsupported-input"
    try:
        template = compile_template(problem, result, current_time, initial_move_id)
        return "stored" if write_template(key, template) else "too-large"
    except CACHE_ERRORS as error:
        return "not-stored:" + type(error).__name__
