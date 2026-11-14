"""物理候选选择及原样回放的整例验收、输入指纹和响应防篡改边界。"""

from copy import deepcopy
import hashlib
import json

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.pjob_cycle_search.candidate_archive import json_digest
from prototypes.pjob_cycle_search.physical_plan_library import (
    ARTIFACT_TYPE, SCHEMA_VERSION, extract_verified_plan, read_verified_candidate, select_plan_candidate,
    revalidation_task_key,
)


def test_physical_selection_requires_same_initialization_and_actual_update():
    """首排只在相同设备及实际任务下比较 T/q，不因候选名称或列表顺序选错。"""
    rows = [dict(candidate=name,initializationSha256="I",firstUpdateSha256="U",secondsPerProduct=seconds,
                 fullExecutionValidation=status) for name,seconds,status in
            (("unvalidated",1,"pending"),("slow",12,"passed"),("fast",10,"passed"))]
    index = dict(artifactType=ARTIFACT_TYPE,schemaVersion=SCHEMA_VERSION,entries=rows)
    assert select_plan_candidate(index,"I","U")["candidate"] == "fast"
    for initialization,update in (("another-device","U"),("I","another-pjob")):
        with pytest.raises(ValueError,match="没有已验收物理候选"):
            select_plan_candidate(index,initialization,update)


def test_physical_plan_binds_full_generations_and_unchanged_response(tmp_path):
    """只有同工况完整通过日志才能提取；输入包含时间和现场，输出保持原样。"""
    initialization = dict(Robots={},Stations={})
    first = dict(CurrentTime=0,Materials=[dict(ID=1,CurrentModuleName="LP1",SlotID=1)])
    second = dict(CurrentTime=10,Materials=[dict(ID=2,CurrentModuleName="LP1",SlotID=1)])
    response = dict(Feedback="",MoveList=[dict(MoveID=1,MoveType=0,Robot="VTR",MatIDList=[1],
                                             RobotSlotList=[1],SrcStationList=["LA"],SrcSlotList=[1])])
    summary = dict(testId="case-A",strategy="other_alg:test",status="succeeded",validation="passed",recomputeCount=2,makespan=100)
    events = [dict(Describe="AlgInit",Info=initialization)]
    for update in (first,second):
        events.extend((dict(Describe="AlgSchedule",Info=update),dict(Describe="AlgOutput",Info=deepcopy(response))))
    files = {"summary.json":summary,"reproduction-log.json":events,"replay-context.json":{},"movelist.json":response["MoveList"]}
    for name,value in files.items():
        (tmp_path/name).write_text(json.dumps(value),encoding="utf-8")
    record = extract_verified_plan(tmp_path,case_id="case-A",candidate="test")
    assert record["generations"][0]["output"] == response
    assert record["generations"][1]["inputSha256"] == json_digest(second)
    assert record["generations"][0]["inputSha256"] != record["generations"][1]["inputSha256"]
    assert record["periodicClosureProved"] is False
    with pytest.raises(ValueError,match="同工况"):
        extract_verified_plan(tmp_path,case_id="case-B",candidate="test")
    summary["strategy"] = "cycle"
    (tmp_path/"summary.json").write_text(json.dumps(summary),encoding="utf-8")
    with pytest.raises(ValueError,match="内置与外部"):
        extract_verified_plan(tmp_path,case_id="case-A",candidate="test")
    summary["strategy"] = "other_alg:test"
    summary["recomputeCount"] = 3
    (tmp_path/"summary.json").write_text(json.dumps(summary),encoding="utf-8")
    with pytest.raises(ValueError,match="完整代数"):
        extract_verified_plan(tmp_path,case_id="case-A",candidate="test")


@pytest.mark.parametrize("damage", ["content","outside-directory","generation-count"])
def test_physical_response_rejects_tampering_and_wrong_boundary(tmp_path,damage):
    """内容、库路径和真实代数都是回放契约，不能只检查候选名称。"""
    record = dict(initializationSha256="I",firstUpdateSha256="U",generations=[dict(inputSha256="U",output={})])
    path = tmp_path/"plan.json"
    path.write_text(json.dumps(record),encoding="utf-8")
    entry = dict(planFile=path.name,planSha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                 initializationSha256="I",firstUpdateSha256="U",generationCount=1)
    assert read_verified_candidate(tmp_path,entry) == record
    if damage == "content":
        path.write_text("{}",encoding="utf-8")
    elif damage == "outside-directory":
        entry["planFile"] = "../another.json"
    else:
        entry["generationCount"] = 2
    with pytest.raises(ValueError):
        read_verified_candidate(tmp_path,entry)


def test_revalidation_task_key_is_separate_from_strict_runtime_state_key():
    """研究重验可重新验证站点现场，正式回放仍绑定完整压力、历史和物料状态。"""
    first = dict(CurrentTime=10,Materials=[dict(ID=1,Route="A")],Robots=dict(VTR=dict(Slot=[1])),
                 Stations=dict(LA=dict(LastItem="ATR")),MoveStates=[])
    changed = deepcopy(first)
    changed["Stations"]["LA"]["LastItem"] = "VTR"
    changed["MoveStates"] = [dict(MoveID=1,MoveState=2)]
    assert revalidation_task_key(first) == revalidation_task_key(changed)
    assert json_digest(first) != json_digest(changed)
    changed["Materials"][0]["Route"] = "B"
    assert revalidation_task_key(first) != revalidation_task_key(changed)
