"""次数族证明测试的隔离设备、相位数值夹具与完整证书构建，不修改主数据。"""
import json
from pathlib import Path
import shutil

import pytest

from prototypes.loadlock_research import family_phase_inequalities as proof
from prototypes.loadlock_research import search_dedicated_machine as machine_research


def build_frequency_family_certificate(tmp_path,monkeypatch):
    """复制设备与路线快照，离线构造首单元和证明，返回新证书路径及内容。

    需要可选 Gurobi 与 PSEV300 数据；缺少时明确跳过。固定数值夹具仅作为
    待证公式输入，必须重新通过全部符号结构与精确不等式证明。
    """
    pytest.importorskip('gurobipy')
    template=proof.template;family=template.family
    if not family.pressure.DEVICE_PATH.is_file():pytest.skip('恢复 PSEV300 设备与路线后运行')
    device=tmp_path/'device.json';shutil.copyfile(family.pressure.DEVICE_PATH,device)
    monkeypatch.setattr(family.pressure,'DEVICE_PATH',device)
    overview=machine_research.get_workspace_device_overview(machine_research.DEVICE_ID)
    snapshot=tmp_path/'overview.json';snapshot.write_text(json.dumps(overview),encoding='utf-8')
    monkeypatch.setattr(machine_research,'get_workspace_device_overview',lambda _:json.loads(snapshot.read_bytes()))
    seed=tmp_path/'seed.json';seed.write_text(json.dumps(family.certify_cell(90)),encoding='utf-8')
    template_path=tmp_path/'template.json';template_path.write_text(json.dumps(template.build_template(seed)),encoding='utf-8')
    values=json.loads((Path(__file__).parent/'frequency_family_phase_values.json').read_bytes())
    candidate=dict(schemaVersion=1,artifactType='conjectured-frequency-family-phase-formulas',
        sourceHashes=template.source_hashes(),rows=values['rows'])
    candidate_path=tmp_path/'formulas.json';candidate_path.write_text(json.dumps(candidate),encoding='utf-8')
    certificate=proof.certify_formulas(candidate_path,template_path)
    path=tmp_path/'proof.json';path.write_text(json.dumps(certificate),encoding='utf-8')
    return path,certificate
