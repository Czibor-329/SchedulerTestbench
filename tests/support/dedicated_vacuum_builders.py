"""构造固定两片压力批研究的最小单进单出设备，不读取公司数据。

夹具显式保留单手 ATR、双手 VTR、双槽锁与可选 Aligner，所有时长为合成秒数。
"""
from app.backend import bootstrap  # 初始化本仓库算法的规范导入路径。
from src.domain.model import Chamber, Problem, Robot, Stage, Wafer


def dedicated_problem(wafer_count=3, *, include_aligner=False):
    """返回独立领域模型；产品走 LA 入、LB 出，同一 PJob，槽位回到原处。"""
    names = ['LP', 'LA', 'LB', 'PM', *(['Aligner'] if include_aligner else [])]
    chambers = {}
    for name in names:
        station_type = 'LoadPort' if name == 'LP' else 'LoadLock' if name in ('LA', 'LB') else 'ProcessChamber'
        capacity = wafer_count if name == 'LP' else 2 if name in ('LA', 'LB') else 1
        chambers[name] = Chamber(name, station_type, capacity,
            pump_time=3 if station_type == 'LoadLock' else None,
            vent_time=4 if station_type == 'LoadLock' else None,
            pick_prepare_time={'ATR':1,'VTR':1}, pick_complete_time={'ATR':1,'VTR':1},
            place_prepare_time={'ATR':1,'VTR':1}, place_complete_time={'ATR':1,'VTR':1},
            environment_by_robot={'ATR':'ATM','VTR':'VAC'} if station_type == 'LoadLock' else {})
    scopes = {'ATR':['LP','LA','LB', *(['Aligner'] if include_aligner else [])], 'VTR':['LA','LB','PM']}
    robots = {name:Robot(name, scope, 1 if name == 'ATR' else 2, name == 'VTR',
        {s:1.0 for s in scope}, {s:1.0 for s in scope}, [{'Time':1.0}]) for name,scope in scopes.items()}
    wafers = []
    for number in range(wafer_count):
        stages = [Stage(0,'LP','source',0,'','ATR',-1,slot=number)]
        if include_aligner:
            stages.append(Stage(len(stages),'Aligner','process',2,'ATR','ATR',-1))
        stages.extend([
            Stage(len(stages),'LA','loadlock',3,'ATR','VTR',-1,'entry',slot=0,slot_options_by_chamber={'LA':(1,2)}),
            Stage(len(stages)+1,'PM','process',5,'VTR','VTR',-1),
            Stage(len(stages)+2,'LB','loadlock',4,'VTR','ATR',-1,'exit',slot=0,slot_options_by_chamber={'LB':(1,2)}),
            Stage(len(stages)+3,'LP','sink',0,'ATR','',-1,slot=number)])
        wafers.append(Wafer(number,number,'dedicated',number,stages,
            [s.out_robot for s in stages[:-1]],pjob_name='P1',cjob_id='C1'))
    return Problem(chambers,robots,wafers)
