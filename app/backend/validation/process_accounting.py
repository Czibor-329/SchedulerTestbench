"""产品配方的运行时访问索引、状态变量累计和 WAC 到期待办。

显式 ProcessMove 与省略的零秒产品工艺共用同一记账语义。单腔按 PJob 隔离，
双腔一次同步工艺只记一次配方增量；不负责搬运、槽位完成态或清洁任务复位。
规则见 D:/ct-scheduler-docs/pages/algorithm/05-cleaning.md。
"""
from collections.abc import Mapping

from .move_state import TIME_TOLERANCE


def product_visit_recipes(payload):
    """从标准运行输入建立（物料、StepID、PM）到配方索引，物料 Route 优先。

    OriginRoute 为 MatList 和所属产品补齐缺项，不修改输入；空配方仍保留空值。
    """
    result, materials_by_job = {}, {}

    def add_route(material_id, route):
        """记录指定物料的加工访问，保留先前更具体的 Route 定义。"""
        for step in route.get('RouteSteps', []) or []:
            if not isinstance(step, Mapping) or not step.get('NeedProcess'):
                continue
            for visit in step.get('Visits', []) or []:
                if isinstance(visit, Mapping) and visit.get('StationName'):
                    result.setdefault((str(material_id), str(step.get('StepID', '')), str(visit['StationName'])),
                                      str(visit.get('ProcessRecipe') or ''))

    for material in payload.get('Materials', []) or []:
        if not isinstance(material, Mapping):
            continue
        identifier = str(material.get('ID', material.get('MatID', '')))
        if not identifier:
            continue
        add_route(identifier, material.get('Route') or {})
        materials_by_job.setdefault(str(material.get('PJobName') or ''), set()).add(identifier)
    for job in payload.get('ProcessJobs', []) or []:
        if not isinstance(job, Mapping):
            continue
        identifiers = {str(value) for value in job.get('MatList', []) or []}
        if job.get('JobName'):
            identifiers.update(materials_by_job.get(str(job['JobName']), ()))
        for identifier in identifiers - {''}:
            add_route(identifier, job.get('OriginRoute') or {})
    return result


def implicit_product_visit(state, station_name, material):
    """解析省略工艺的配方及来源工步；有记账影响的重入歧义返回 None。

    兼容无计数旧输出未回写 StepID 的零秒访问；有权重或 WAC 规则时不得猜测。
    """
    identifier, step = str(material.material_id), str(material.step_id) if material.step_id is not None else ''
    steps = state.process_steps_by_material_station.get((identifier, station_name), set())
    key = (identifier, step, station_name)
    if step in steps or key in state.zero_duration_process_steps:
        return state.product_visit_recipes.get(key, ''), step
    if len(steps) == 1:
        resolved = next(iter(steps))
        return state.product_visit_recipes.get((identifier, resolved, station_name), ''), resolved
    recipes = {state.product_visit_recipes.get((identifier, candidate, station_name), '') for candidate in steps}
    if any(state.process_recipe_weights.get((station_name, recipe)) or
           state.clean_wac_trigger_rules.get((station_name, recipe)) for recipe in recipes):
        return None
    return '', step


def apply_recipe_accounting(state, station, recipe_name, product_pjobs, process_steps_by_pjob):
    """一次实际或隐式同步工艺完成后累计配方权重，并锁定来源 Visit 的 WAC。

    product_pjobs 指明计数归属，process_steps_by_pjob 用于重入规则匹配。
    本函数直接更新 state，调用方须确保每次逻辑工艺只调用一次；不按槽位数倍增。
    """
    for variable_name, increment in state.process_recipe_weights.get((station.name, recipe_name), {}).items():
        if (state.uses_pjob_scoped_wac(station) and state.is_wac_counter_variable(station.name, variable_name)
                and product_pjobs):
            for pjob_name in sorted(product_pjobs):
                state.add_wac_counter(station, pjob_name, variable_name, increment)
        else:
            state.add_wac_counter(station, '', variable_name, increment)
    for rule_pjob, variable_name, lower, task_name, source_step in state.clean_wac_trigger_rules.get((station.name, recipe_name), ()):
        for pjob_name in {rule_pjob} if rule_pjob else set(process_steps_by_pjob):
            if pjob_name not in process_steps_by_pjob:
                continue
            if source_step is not None and source_step not in process_steps_by_pjob[pjob_name]:
                continue
            if state.wac_counter_value(station, pjob_name, variable_name) + TIME_TOLERANCE >= lower:
                state.pending_wac_obligations.add((station.name, pjob_name, variable_name, task_name))
