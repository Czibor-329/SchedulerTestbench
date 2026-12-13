"""FIFO 工单及精确计时。Python 按物理资源复算原始时钟，也用于独立穷举。"""
from dataclasses import dataclass


@dataclass(slots=True)
class Arc:
    """I/O 是 ATR 搬运，A/D 是 VTR 访问锁，B/C 是 VTR 放入和取出某道工序的 PM。"""
    op: str
    i: int
    station: str
    r: int
    switch: int
    # (资源下标，机器人转位，站点准备，实际取放，站点关门及后续工艺)
    visits: tuple
    stage: int | None = None

    def advance(self, clocks):
        """站点和机器人各自准备，取放只等待二者中较晚的一方。"""
        t = list(clocks)
        for s, turn, pre, action, tail in self.visits:
            t[self.r] = max(t[self.r] + turn, t[s] + pre) + action
            t[s] = t[self.r] + tail
        return tuple(t)


def start_state(case):
    """计数依次是 I、O、A、各工序的 B 和 C、D，随后是机械手位置和锁状态。"""
    locks = tuple(("ATR", (), ()) for _ in case.locks)
    return (0,) * len(case.final_counts) + (*case.initial, locks)


def complete(case, state):
    """所有晶圆都已走完每一道工序并回到原盒。"""
    return state[:-3] == case.final_counts


def moves(case, state, src=None):
    """不按成本、工期或数量过滤。每个工步只能从本步的 FIFO 队首取片。"""
    u,v,a,*counts,d,atr,vtr,locks = state
    # 某组内的占用数为已放入数减已取出数，其余在途晶圆都在 VTR 手上。
    held = a - d - sum(counts[::2]) + sum(counts[1::2])

    def visit(r, prev, name, loaded, pick, switch=0, tail=0):
        robot = case.resources[r]
        pre,op,post = case.service[robot,name,"Pick" if pick else "Place"]
        return (case.idx[name], case.travel[robot,prev,name,int(loaded)], switch+pre, op, post+tail)

    def advance_pm(index, pm):
        updated = counts.copy()
        updated[index] += 1
        return (u,v,a,*updated,d,atr,pm,locks)

    # 限时段从 PM 取出后禁止插入其它 VTR 取放。ATR 与锁仍可同时工作。
    direct = None
    for k, stage in enumerate(case.stages[:-1]):
        picked = counts[2*k+1]
        if picked:
            i = stage.queue[picked-1]
            if stage.qtime[i] >= 0 and counts[2*k+2] <= case.stages[k+1].rank[i]:
                direct = k+1, i
                break
    for k, stage in enumerate(case.stages):
        b, c = counts[2*k:2*k+2]
        if b < len(stage.queue):
            i = stage.queue[b]
            # Dummy 由锁直接送到所属工序。产品必须已离开前一工序。
            ready = i < a if k == 0 or case.trips[i].clean else case.stages[k-1].rank[i] < counts[2*k-1]
            if ready and c >= stage.required[i] and (direct is None or direct == (k,i)):
                pm = stage.pm[i]
                service = visit(1,vtr,pm,True,False,stage.prepare[i],stage.proc[i])
                yield advance_pm(2*k, pm), Arc("B",i,pm,1,0,(service,),k)
        if direct is None and c < b and held < 2:
            i = stage.queue[c]
            pm = stage.pm[i]
            service = visit(1,vtr,pm,held>0,True,tail=stage.clean[i])
            yield advance_pm(2*k+1, pm), Arc("C",i,pm,1,0,(service,),k)
    if d < case.n:
        last = case.last_stage[d]
        done_processing = case.stages[last].rank[d] < counts[2*last+1]
    for j,name in enumerate(case.locks):
        side,raw,done=locks[j]
        free=len(raw)+len(done)<2
        vent=case.pressure[name,"ATR"] if side!="ATR" else 0
        pump=case.pressure[name,"VTR"] if side!="VTR" else 0
        def change(*entry):
            return locks[:j]+(entry,)+locks[j+1:]
        if side=="ATR" or not raw:
            if free and u<case.n and v >= case.trips[u].returned and name in case.locks_in:
                lp=case.ports[u]
                yield (u+1,v,a,*counts,d,name,vtr,change("ATR",raw+(u,),done)), Arc("I",u,name,0,vent,(
                    visit(0,atr,lp,False,True),visit(0,lp,name,True,False,vent)))
            if done and done[0]==v:
                lp=case.ports[v]
                yield (u,v+1,a,*counts,d,lp,vtr,change("ATR",raw,done[1:])), Arc("O",v,name,0,vent,(
                    visit(0,atr,name,False,True,vent),visit(0,name,lp,True,False)))
        if direct is None and (side=="VTR" or not done):
            if raw and raw[0]==a and held<2:
                yield (u,v,a+1,*counts,d,atr,name,change("VTR",raw[1:],done)), Arc("A",a,name,1,pump,(
                    visit(1,vtr,name,held>0,True,pump),))
            if free and d<case.n and done_processing and name in case.locks_out:
                yield (u,v,a,*counts,d+1,atr,name,change("VTR",raw,done+(d,))), Arc("D",d,name,1,pump,(
                    visit(1,vtr,name,True,False,pump),))


def decode(case, code):
    """重建求解器选中的每一步，同时核对物理可执行性。小写代表第二把锁。"""
    state = start_state(case)
    path = []
    for index, token in enumerate(code):
        for dest, arc in moves(case, state):
            if arc.stage is None:
                symbol = arc.op if arc.station == case.locks[0] else arc.op.lower()
            else:
                # 与 labels.cpp 约定的 4 对 PM 工单依次为 BC、EF、GH、JK。
                symbol = ("BEGJ" if arc.op == "B" else "CFHK")[arc.stage]
            if symbol == token:
                state = dest
                path.append(arc)
                break
        else:
            raise RuntimeError(f"第 {index+1} 张工单 {token} 不可执行")
    if not complete(case, state):
        raise RuntimeError("工单路径不完整")
    return path


def end_times(case, path):
    """所有手槽、站点和端口的原始时钟。"""
    t = (0,)*len(case.resources)
    for e in path:
        t = e.advance(t)
    return t
