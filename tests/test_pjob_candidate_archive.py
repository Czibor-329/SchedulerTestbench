"""有限 PJob 候选归档的输入隔离、平台验收门槛和严格回放完整性。"""

import hashlib
import json

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.pjob_cycle_search.candidate_archive import (
    approve_audit, json_digest, read_trace, save_pending,
)
from prototypes.pjob_cycle_search.candidate_catalog import (
    ARTIFACT_TYPE, SCHEMA_VERSION, retain_distinct_candidates, select_candidate,
)


def test_pending_trace_requires_full_execution_acceptance(tmp_path):
    """本地展开不能变成已验收候选，验收后篡改内容也不能继续回放。"""
    key = json_digest(dict(boxSize=25, pjob="A", pressure="VAC"))
    trace = [("pick", "VTR", (1,), "LA", 1, "PM1", 1, (1,), ())]
    path = save_pending(tmp_path, key, "source-v1", trace, dict(actions=1))
    assert read_trace(tmp_path, key, "source-v1", require_accepted=False) == trace
    with pytest.raises(FileNotFoundError):
        read_trace(tmp_path, key, "source-v1", require_accepted=True)
    artifact = tmp_path / "run"
    artifact.mkdir()
    summary = artifact / "summary.json"
    summary.write_text(json.dumps(dict(status="failed", validation="failed", recomputeCount=1)), encoding="utf-8")
    audit = tmp_path / "audit.jsonl"
    audit.write_text(json.dumps(dict(key=key, mode="train")) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="只有统一入口"):
        approve_audit(tmp_path, audit, artifact)
    summary.write_text(json.dumps(dict(status="succeeded", validation="passed", recomputeCount=1)), encoding="utf-8")
    (artifact / "replay-context.json").write_text("{}", encoding="utf-8")
    (artifact / "movelist.json").write_text("[]", encoding="utf-8")
    assert approve_audit(tmp_path, audit, artifact) == [key]
    assert read_trace(tmp_path, key, "source-v1", require_accepted=True) == trace
    approval = json.loads((tmp_path / "accepted" / f"{key}.json").read_bytes())
    assert approval["traceSha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert approval["periodicClosureProved"] is False
    assert approval["qualityCertified"] is False
    payload = json.loads(path.read_bytes())
    payload["trace"][0][4] = 2
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="完整物理验收"):
        read_trace(tmp_path, key, "source-v1", require_accepted=True)


def test_archive_rejects_cross_source_trace_collision_and_incomplete_generations(tmp_path):
    """同键不能换序列；未验收所有代次的整例不能批准；源码变更不复用。"""
    key = "input-v1"
    save_pending(tmp_path, key, "source-v1", [("pick", 1)], {})
    with pytest.raises(ValueError, match="格式、输入键或源码"):
        read_trace(tmp_path, key, "source-v2", require_accepted=False)
    with pytest.raises(ValueError, match="不同候选轨迹"):
        save_pending(tmp_path, key, "source-v1", [("pick", 2)], {})
    artifact = tmp_path / "run"
    artifact.mkdir()
    for name, payload in {"summary.json":dict(status="succeeded", validation="passed", recomputeCount=2),
                          "replay-context.json":{}, "movelist.json":[]}.items():
        (artifact / name).write_text(json.dumps(payload), encoding="utf-8")
    audit = tmp_path / "audit.jsonl"
    audit.write_text(json.dumps(dict(key=key, mode="train")) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="真实重算代数"):
        approve_audit(tmp_path, audit, artifact)
    assert not (tmp_path / "accepted").exists()


def test_archive_input_digest_preserves_job_and_pressure_semantics():
    """字段排序不影响键，而盒数、任务顺序、现场压力和阈值影响键。"""
    original = dict(boxSize=25, pjobs=["A", "B"], pressure="VAC", wac=5)
    assert json_digest(original) == json_digest(dict(reversed(list(original.items()))))
    for change in (dict(boxSize=24), dict(pjobs=["B", "A"]), dict(pressure="ATM"), dict(wac=6)):
        assert json_digest({**original, **change}) != json_digest(original)


def test_candidate_selection_compares_equal_output_and_deduplicates_vacuum_words():
    """保留次优不同动作词，但相同词取最短实现；未知输入不代用其它格的候选。"""
    rows = [dict(candidate=name,secondsPerProduct=seconds,vacuumSequenceSha256=word)
            for name,seconds,word in (("slow",12,"A"),("best",10,"A"),("alternative",11,"B"),("third",13,"C"))]
    retained = retain_distinct_candidates(rows, limit=2)
    assert [row["candidate"] for row in retained] == ["best","alternative"]
    catalog = dict(artifactType=ARTIFACT_TYPE,schemaVersion=SCHEMA_VERSION,
                   cases=[dict(testId="input-A",retained=retained)])
    assert select_candidate(catalog,"input-A")["candidate"] == "best"
    with pytest.raises(ValueError,match="没有已验收候选"):
        select_candidate(catalog,"input-B")
