"""资源负荷放松模型的有理数线性规划核。

只求 max x[0]，约束为 A x <= b、x >= 0，且 b >= 0。零流量提供初始可行基；
使用 Bland 规则避免退化循环，最终以精确对偶可行性核对上界。不依赖外部求解器。
"""

from fractions import Fraction
from typing import Callable, Sequence

MAXIMUM_PIVOTS = 4000
MAXIMUM_VARIABLES = 240
MAXIMUM_CONSTRAINTS = 480


def maximize_resource_flow(
    constraints: Sequence[tuple[dict[int, Fraction], Fraction]],
    variable_count: int,
    should_stop: Callable[[], bool] | None = None,
) -> tuple[Fraction, list[Fraction]]:
    """返回精确最优流量和各约束的对偶权重；超限、无界或取消时明确拒绝。

    constraints 中每项包含稀疏系数和非负右端。输入不被修改；should_stop 在枢轴间
    检查调用者的取消/预算，无可用证书时不输出估计上界。
    """
    if variable_count > MAXIMUM_VARIABLES or len(constraints) > MAXIMUM_CONSTRAINTS:
        raise ValueError("资源模型规模超过当前精确求解上限")
    rows = [{key: Fraction(value) for key, value in coefficients.items() if value}
            for coefficients, _ in constraints]
    values = [Fraction(value) for _, value in constraints]
    if any(value < 0 for value in values):
        raise ValueError("资源模型必须具有零流量可行基")
    basis = [variable_count + index for index in range(len(rows))]
    objective = {0: Fraction(1)}
    optimum = Fraction(0)

    # 字典行表示 basic = value - sum(coefficient * nonbasic)。
    for _ in range(MAXIMUM_PIVOTS):
        if should_stop is not None and should_stop():
            raise TimeoutError("分析已取消或超过时间预算")
        entering = min((key for key, value in objective.items() if value > 0), default=None)
        if entering is None:
            break
        candidates = [(values[index] / row[entering], basis[index], index)
                      for index, row in enumerate(rows) if row.get(entering, 0) > 0]
        if not candidates:
            raise ValueError("必要资源负荷不足，无法得到有限产能上界")
        _, leaving, pivot_index = min(candidates)
        pivot = rows[pivot_index][entering]
        pivot_row = {key: value / pivot for key, value in rows[pivot_index].items() if key != entering}
        pivot_row[leaving] = 1 / pivot
        pivot_value = values[pivot_index] / pivot
        rows[pivot_index], values[pivot_index], basis[pivot_index] = pivot_row, pivot_value, entering
        for index, row in enumerate(rows):
            if index == pivot_index:
                continue
            factor = row.pop(entering, Fraction(0))
            if factor:
                values[index] -= factor * pivot_value
                for key, value in pivot_row.items():
                    updated = row.get(key, 0) - factor * value
                    if updated:
                        row[key] = updated
                    else:
                        row.pop(key, None)
        factor = objective.pop(entering)
        optimum += factor * pivot_value
        for key, value in pivot_row.items():
            updated = objective.get(key, 0) - factor * value
            if updated:
                objective[key] = updated
            else:
                objective.pop(key, None)
    else:
        raise ValueError("资源模型未在枢轴预算内取得上界证书")

    # 不以浮点容差宣称可行；独立验证 A^T y >= c、y >= 0 和同值目标。
    dual = [-objective.get(variable_count + index, Fraction(0)) for index in range(len(rows))]
    for variable in range(variable_count):
        covered = sum((coefficients.get(variable, 0) * weight
                       for (coefficients, _), weight in zip(constraints, dual)), Fraction(0))
        if covered < int(variable == 0):
            raise ValueError("资源上界的对偶证书不成立")
    if any(weight < 0 for weight in dual) or sum(
        (right * weight for (_, right), weight in zip(constraints, dual)), Fraction(0)
    ) != optimum:
        raise ValueError("资源上界的对偶证书不成立")
    return optimum, dual
