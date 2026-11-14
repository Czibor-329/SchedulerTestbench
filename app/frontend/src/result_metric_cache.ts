/**
 * 首页扩展指标缓存：按显示上下文和测试的运行制品管理有效期。
 * 新测试完成不清空已有指标；异步分析只能写回仍属于当前上下文的同一份制品。
 */

/** 创建独立的页面指标缓存控制器；无输入，不访问网络或持久化存储。 */
export function createResultMetricCache() {
  let contextKey = "";
  let generation = Symbol();
  let sources = new Map<string, string>();
  const values = new Map<string, Record<string, string>>();
  const details = new Map<string, Record<string, string>>();

  return {
    /** 同步设备、组及可分析制品，返回本轮上下文令牌；指标选择不属于制品有效期。 */
    synchronize(key: string, results: readonly { testId: string; resultUrl: string }[]): symbol {
      if (key !== contextKey) {
        contextKey = key;
        generation = Symbol();
        values.clear();
        details.clear();
      }
      const nextSources = new Map(results.map(item => [String(item.testId), String(item.resultUrl)]));
      for (const testId of values.keys()) {
        if (!nextSources.has(testId) || nextSources.get(testId) !== sources.get(testId)) {
          values.delete(testId);
          details.delete(testId);
        }
      }
      sources = nextSources;
      return generation;
    },
    /** 判断分析任务的上下文是否仍有效；追加结果不使已有任务过期。 */
    isCurrent(token: symbol): boolean { return token === generation; },
    /** 返回当前测试已计算的指标；未计算或制品失效时返回 undefined。 */
    get(testId: string): Record<string, string> | undefined { return values.get(testId); },
    /** 返回同一运行制品的指标说明，包括未能计算的原因。 */
    getDetails(testId: string): Record<string, string> | undefined { return details.get(testId); },
    /** 发布单行分析；拒绝旧上下文、重跑前或已移除的制品，返回是否写入。 */
    publish(token: symbol, testId: string, resultUrl: string, metrics: Record<string, string>, metricDetails: Record<string, string> = {}): boolean {
      if (token !== generation || sources.get(testId) !== resultUrl) return false;
      // 分析只请求所选指标，未计算列的空值不能抹掉同一制品已有的数值。
      const merged = { ...values.get(testId) };
      for (const [metricId, value] of Object.entries(metrics)) {
        if (value && value !== "—") merged[metricId] = value;
      }
      values.set(testId, merged);
      details.set(testId, { ...details.get(testId), ...metricDetails });
      return true;
    },
  };
}

/**
 * 投影首页产能文案：优先采用已完成的扩展分析，再使用轻量分析；统一附加公司基线。
 * 输入为同一制品的分析值、缓存指标及可空基线，返回表格和 CSV 共用的显示文本，无副作用。
 */
export function resultProductionText(
  analysisThroughput: unknown, metrics: Record<string, string> | undefined, companyBaseline: number | null,
): string {
  const throughput = [metrics?.throughput, analysisThroughput]
    .map(value => Number(value)).find(value => Number.isFinite(value) && value > 0);
  if (companyBaseline === null) return throughput === undefined ? "—" : throughput.toFixed(1);
  return `${throughput === undefined ? "-" : throughput.toFixed(1)}/${companyBaseline.toFixed(1)}`;
}
