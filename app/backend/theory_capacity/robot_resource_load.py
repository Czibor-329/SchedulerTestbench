"""与动作次序无关的机器人带片搬运和单槽空载流量平衡。

带片按最短授权计时路径与最大持片容量放松；单槽机器人每次取放一片，必须通过
空载移动平衡各站点的取放次数。双槽及组合动作的空载重排仍放松，不猜测固定循环。
"""

from fractions import Fraction
from app.backend.theory_capacity.dedicated_loadlock_capacity import _capacity, _transfer, LOADED_TRANSFER, EMPTY_TRANSFER


def loaded_transfer_work(problem, product, index, option):
    """从当前站点出发的必需带片移动，取下一站最短路径并按最大持片数乐观摊销。"""
    if not option.pick_robot or index + 1 >= len(product):
        return Fraction(0)
    robot = problem.robots[option.pick_robot]
    return min(_transfer(robot, option.station, target.station, LOADED_TRANSFER)
               for target in product[index + 1]) / max(1, _capacity(robot))


def empty_transfer_constraints(problem, balances, first_variable):
    """返回单槽空载重排的平衡约束、机器人时间行和变量末尾；不改变输入。

balances 为 Robot→Station→通行变量净取放系数。每站到达与离开守恒，空载可经
任意站最短路径，允许理想次序；这是必要流量而不是要求实际按这些边执行。
    """
    constraints, work, next_variable = [], {}, first_variable
    for robot_name, stations in balances.items():
        robot = problem.robots[robot_name]
        if _capacity(robot) != 1:
            continue
        rows = {name: dict(row) for name, row in stations.items()}
        times = work.setdefault(robot_name, {})
        for source in rows:
            for target in rows:
                if source == target:
                    continue
                rows[source][next_variable] = -Fraction(1)
                rows[target][next_variable] = Fraction(1)
                times[next_variable] = _transfer(robot, source, target, EMPTY_TRANSFER)
                next_variable += 1
        for name, row in rows.items():
            constraints.append((row, Fraction(0), f"机器人 {robot_name}/{name} 空载平衡"))
            constraints.append(({key: -value for key, value in row.items()}, Fraction(0),
                                f"机器人 {robot_name}/{name} 空载平衡"))
    return next_variable, constraints, work
