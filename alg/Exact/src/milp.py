"""全状态动态规划与 Gurobi 精确联接。目标优先于十秒软预算。"""
from collections import defaultdict
from pathlib import Path
from time import perf_counter
import gurobipy as gp
from gurobipy import GRB
from .orders import decode, end_times
from .problem import MS
import subprocess


def layout(case):
    """C++ 时钟顺序与平台名称互译，初始朝向可以不在路线内。"""
    pms = list(case.pm_names)
    ports = list(dict.fromkeys(case.ports))
    locks = list(case.locks)
    for group, name in ((ports, case.initial[0]), (pms, case.initial[1])):
        if name not in group and name not in locks:
            group.append(name)
    if len(pms)>4 or len(ports)>4:
        raise ValueError("支持至多 4 个 PM 和 4 个 LP")
    return ["ATR","VTR"]+locks+[None]*(2-len(locks))+pms+[None]*(4-len(pms))+ports+[None]*(4-len(ports))


def encode(case,depth):
    """-4 格式按行程写出端口、复用前驱、实际访问和限时直送标记，工时为整数毫秒。"""
    names=layout(case)
    def mask(group):
        return sum(1<<j for j,s in enumerate(case.locks) if s in group)
    values = [-4,case.n,len(case.stages),len(case.locks),mask(case.locks_in),mask(case.locks_out),
              *(names.index(s) for s in case.initial),depth]
    for i,port in enumerate(case.ports):
        values.extend((names.index(port), case.trips[i].returned))
        for stage in case.stages:
            if i in stage.rank:
                values.extend((names.index(stage.pm[i]),stage.prepare[i],stage.proc[i],stage.clean[i],
                               int(stage.qtime[i] >= 0)))
            else:
                values.append(0)
    for r in ("ATR","VTR"):
        for s in names:
            for act in ("Place","Pick"):
                values.extend(case.service.get((r,s,act),(0,0,0)))
            for dest in names:
                values.extend(case.travel.get((r,s,dest,k),0) for k in (0,1))
    for s in case.locks:
        values.extend(case.pressure[s,r] for r in ("ATR","VTR"))
    return ' '.join(map(str,values))


def check_data(case):
    """检查整数上界、机构参数和 LP 时钟消元条件，拒绝用零代替缺失的动作。"""
    ports=set(case.ports)
    times=[]
    for r,stations,origin in (("ATR",ports.union(case.locks),case.initial[0]),
                              ("VTR",set(case.pm_names).union(case.locks),case.initial[1])):
        for st in stations:
            for kind in ("Pick","Place"):
                times.extend(case.service[r,st,kind])
            for prev in stations.union([origin]):
                for loaded in (0,1):
                    times.append(case.travel[r,prev,st,loaded])
    lp_gap=max(max(case.service["ATR",lp,k][0] for k in ("Pick","Place"))+
               max(case.service["ATR",lp,k][2] for k in ("Pick","Place")) for lp in ports)
    if lp_gap>min(case.service["ATR",lock,k][1] for lock in case.locks for k in ("Pick","Place")):
        raise ValueError("当前设备的 LP 开关门时长超出单手 ATR 时钟消元条件")
    times.extend(case.pressure[s,r] for s in case.locks for r in ("ATR","VTR"))
    work = [duration for stage in case.stages for duration in stage.prepare + stage.proc + stage.clean]
    # 每次取放至多包含转位、切压、开门、取放和关门，另加各工序的加工和清洁。
    bound=sum(work)+case.n*case.last_step*5*max(times)
    if min(times+work)<0 or bound>900_000_000:
        raise ValueError("工时必须非负且总时长在整数毫秒范围内")


def frontier(case):
    """按剩余 6 张工单分界，输出全部可达接点的非支配前缀和完整尾段。"""
    check_data(case)
    depth=max(0,case.order_count-6)
    exe=Path(__file__).with_name("labels.exe")
    if not exe.is_file():
        raise RuntimeError("缺少精确状态计算程序 labels.exe，请从项目重新部署")
    run=subprocess.run([str(exe)],input=encode(case,depth),capture_output=True,text=True,
                       creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if run.returncode:
        raise RuntimeError(f"全状态计算未完成，退出码 {run.returncode}，未返回近似解")
    lines=iter(run.stdout.splitlines())
    nodes,labels,tried=map(int,next(lines).split())
    groups=defaultdict(lambda: ([],[]))
    for line in lines:
        side,state,code,*times=line.split()
        groups[int(state)][int(side=="S")].append(("" if code=="-" else code,tuple(map(int,times))))
    if not groups or any(not p or not s for p,s in groups.values()):
        raise RuntimeError("不存在完整的前后段联接")
    stats=dict(nodes=nodes,labels=labels,transitions=tried,depth=depth,states=len(groups),
               prefixes=sum(len(p) for p,s in groups.values()),suffixes=sum(len(s) for p,s in groups.values()))
    return groups,stats


def optimize(case, env, threads=4, log=None):
    """前缀和后缀只能在同一状态配对，用二元变量选择，用连续变量表达最晚释放时刻。"""
    start=perf_counter()
    groups,stats=frontier(case)
    stats["graph_s"]=perf_counter()-start
    with gp.Model("complete_FIFO",env=env) as model:
        if log:
            model.Params.LogFile=str(log)
        model.Params.Threads=threads
        model.Params.MIPGap=0
        model.Params.MIPGapAbs=0
        model.Params.IntFeasTol=1e-9
        model.Params.FeasibilityTol=1e-9
        model.Params.Seed=17
        prefix_vars=[]
        links=[]
        for state,(p,s) in groups.items():
            x=[model.addVar(vtype=GRB.BINARY) for _ in p]
            y=[model.addVar(vtype=GRB.BINARY) for _ in s]
            z=model.addVar(obj=1, name=f"C_{state}")
            prefix_vars.extend(x)
            model.addLConstr(gp.quicksum(x)-gp.quicksum(y)==0)
            # 没有被选中的接点两侧均为零，局部工期可以取零。无需大 M。
            both=x+y
            for col in zip(*(v for _,v in p+s)):
                model.addLConstr(z>=gp.LinExpr(col,both))
            links.append((x,y,p,s))
        model.addLConstr(gp.quicksum(prefix_vars)==1)
        model.update()
        stats.update(build_s=perf_counter()-start, binary=model.NumBinVars,
                     vars=model.NumVars,rows=model.NumConstrs)
        model.optimize()
        if model.Status!=GRB.OPTIMAL or not model.SolCount:
            raise RuntimeError(f"Gurobi 未证明最优，状态 {model.Status}。未返回近似计划")
        for x,y,p,s in links:
            i=next((i for i,v in enumerate(x) if v.X>0.5),None)
            if i is not None:
                j,=[j for j,v in enumerate(y) if v.X>0.5]
                path=decode(case,p[i][0]+s[j][0])
                break
        else:
            raise RuntimeError("未能还原最优解")
        duration=max(end_times(case,path))
        if abs(model.ObjVal-duration)>0.001 or abs(model.ObjBound-duration)>0.001:
            raise RuntimeError(f"真实重放工期 {duration} ms、目标 {model.ObjVal} 和下界 {model.ObjBound} 不一致")
        stats.update(runtime_s=model.Runtime,status=model.Status,solutions=model.SolCount,
                     source="gurobi", objective_s=duration/MS, bound_s=model.ObjBound/MS,
                     gap=model.MIPGap, nodes_searched=model.NodeCount, proven_optimal=True)
        return path,stats
