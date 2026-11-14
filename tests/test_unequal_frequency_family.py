"""参数化访问族的结构环、整数选择和连续最优单元契约。

代数测试独立穷举次数比较；物理图集成使用隔离设备副本，避免把公式拟合当证明。
"""
from copy import deepcopy
from fractions import Fraction as F
import json
import shutil

import pytest

import pytest as _pytest
_pytest.importorskip("prototypes", reason="离线研究目录未提供；恢复 prototypes 后可运行研究测试")

from prototypes.loadlock_research import unequal_frequency_family as family
from prototypes.loadlock_research import search_dedicated_machine as machine_research


def test_frequency_family_two_integer_candidates_match_independent_enumeration():
    """跨阈值、两类交点及大参数核对精确最小值，百万秒选择不能枚举数十万个 k。"""
    constants=dict(pm1=F('15.56'),pm2=F('13.03'),reorder=F('114.89'),inlet=F('58.11'))
    parameters=[F('329.11'),F('329.110001'),F(400),F(1000),F(1500),F(4000)]
    for k in (90,355,1000):
        contact=family.switch_parameter(constants,k)
        parameters.extend((contact-F(1,1000000),contact,contact+F(1,1000000)))
    for parameter in parameters:
        result=family.select_repeats(constants,parameter)
        brute=min(max(F('58.11'),(k*(parameter+F('15.56'))+F('114.89'))/(3*k+1),
                      (k+1)*(parameter+F('13.03'))/(3*k+1)) for k in range(2,2001))
        assert F(result['boundSecondsPerProduct'])==brute
        assert 1<=len(result['candidates'])<=2
        assert not result['achievabilityProved']
    result=family.select_repeats(constants,1000000)
    assert result['candidates']==[395216,395217]
    assert result['selectedRepeats']==395217
    assert family.select_repeats(constants,F('329.11'))['thresholdTie']
    with pytest.raises(ValueError,match='短加工段'):
        family.select_repeats(constants,329)


def test_frequency_family_word_has_one_duplicate_pm2_at_cycle_cut():
    """真实排序器必须产生解析推导使用的重复字；小周期与长周期均保留同一切口语义。"""
    for k in (2,3,7,90,355):
        rows=family.pressure.material_word([k,k+1,k])
        assert [row['chamber'] for row in rows]==['PM2','PM1','PM3']*k+['PM2']
        assert [row['lockOutgoing'] for row in rows[:4]]==[-4,-1,-3,-2]
        assert rows[3*k-1]['lockOutgoing']==3*k-5


@pytest.mark.dataset
@pytest.mark.integration
@pytest.mark.external_model
def test_frequency_family_cell_reaches_infinite_family_bound_and_replays_without_solver(tmp_path,monkeypatch):
    """首个有效单元的两个边界和内部相位均可查询；篡改窗口、图或下界必须被拒绝。"""
    pytest.importorskip('gurobipy')
    if not family.pressure.DEVICE_PATH.is_file():pytest.skip('恢复 PSEV300 设备与路线后运行')
    copied=tmp_path/'device.json'
    shutil.copyfile(family.pressure.DEVICE_PATH,copied)
    monkeypatch.setattr(family.pressure,'DEVICE_PATH',copied)
    overview=machine_research.get_workspace_device_overview(machine_research.DEVICE_ID)
    snapshot=tmp_path/'overview.json'
    snapshot.write_text(json.dumps(overview),encoding='utf-8')
    monkeypatch.setattr(machine_research,'get_workspace_device_overview',lambda _:json.loads(snapshot.read_bytes()))
    record=family.certify_cell(90)
    path=tmp_path/'cell.json'
    path.write_text(json.dumps(record),encoding='utf-8')

    def reject(*_args,**_kwargs):
        """已保存单元的载入、插值和物理导出不得重新优化。"""
        raise AssertionError('unexpected optimizer')

    monkeypatch.setattr(family.full,'exact_potentials',reject)
    monkeypatch.setattr(family.pressure,'solve_point',reject)
    checked,timing=family.checked_cell(path)
    parameters=[F(vertex['parameter']) for vertex in checked['vertices']]
    parameters.append((parameters[0]+parameters[1])/2)
    for parameter in parameters:
        query=family.instantiate(checked,parameter)
        result=family.full.windows.cold_window(checked,query,timing,-12)
        assert result['physical']['passed'] and result['physical']['allProductsReturned']
        assert result['interiorEvidence']['phaseOriginSpread']<1e-6
        assert query['familyOptimalOnCell'] and not query['globalOptimalityProved']
        assert result['searchCalls']==0
    with pytest.raises(ValueError,match='超出'):
        family.instantiate(checked,parameters[0]-1)
    for damage in ('boundary','mapping','constant'):
        bad=deepcopy(checked)
        if damage=='boundary':bad['vertices'][0]['parameter']='0'
        elif damage=='mapping':bad['materialMapping']['0']['send']+=1
        else:bad['constants']['reorder']='114'
        path.write_text(json.dumps(bad),encoding='utf-8')
        with pytest.raises(ValueError,match='边界不匹配|真实建图不一致'):
            family.checked_cell(path)
