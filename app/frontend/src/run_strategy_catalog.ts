/** 控制运行首页可选的策略和展示名称；不改变后端策略标识或健康状态。 */

const strategyDisplayNames = new Map([
  ["cycle", "Cycle"],
  ["other_alg:GurobiMILP", "Gurobi MILP"],
]);

interface RunStrategy {
  strategy: string;
  name: string;
  available?: boolean;
}

/** 从健康检查清单读取全部策略，只替换名称，保留可用性和运行参数。 */
export function visibleRunStrategies<T extends RunStrategy>(algorithms: readonly T[] | null | undefined): T[] {
  if (!Array.isArray(algorithms)) return [];
  return algorithms
    .map(algorithm => ({ ...algorithm, name: runStrategyDisplayName(algorithm.strategy, algorithm.name) }));
}

/** 返回界面名称，旧运行记录中的其他策略仍使用原名称或标识。 */
export function runStrategyDisplayName(strategy: string, originalName?: string): string {
  return strategyDisplayNames.get(strategy) ?? (originalName || strategy);
}
