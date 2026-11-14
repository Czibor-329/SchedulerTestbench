/** 首页指标缓存的增量显示与异步结果隔离；由统一入口编译当前 TypeScript。 */
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createResultMetricCache, resultProductionText } = require(process.env.CT_RUN_WORKSPACE_TEST_BUILD);
const { createResultTableState, projectResultTablePage, renderResultTable, resultTableMetricsCsv } = require(process.env.CT_RESULT_TABLE_TEST_BUILD);

test("新增测试完成或指标请求失败时，已有指标持续保留，较早任务仍可补齐有效制品", () => {
  const cache = createResultMetricCache();
  const first = { testId: "first", resultUrl: "/api/results/run-1" };
  const second = { testId: "second", resultUrl: "/api/results/run-2" };
  const token = cache.synchronize("device/group/metrics", [first]);
  const metrics = { company_capacity_ratio: "0.80", bottleneck_candidates: "57.64", makespan: "17245.29" };
  cache.publish(token, first.testId, first.resultUrl, metrics);
  const next = cache.synchronize("device/group/metrics", [first, second]);
  assert.equal(next, token);
  assert.deepEqual(cache.get("first"), metrics);
  assert.equal(cache.get("second"), undefined);
  // 新任务尚未返回（包括失败）时不需要清空缓存；旧任务只补写自己的制品。
  assert.equal(cache.publish(token, first.testId, first.resultUrl, metrics), true);
  cache.publish(next, second.testId, second.resultUrl, { makespan: "18838.37" });
  cache.synchronize("device/group/metrics", [first, second]);
  assert.deepEqual(cache.get("first"), metrics);
  assert.equal(cache.get("second").makespan, "18838.37");
});

test("重跑只失效目标测试，旧制品的延迟响应不能覆盖新结果", () => {
  const cache = createResultMetricCache();
  const first = { testId: "first", resultUrl: "/api/results/old" };
  const second = { testId: "second", resultUrl: "/api/results/other" };
  const token = cache.synchronize("scope", [first, second]);
  cache.publish(token, "first", first.resultUrl, { makespan: "1" });
  cache.publish(token, "second", second.resultUrl, { makespan: "2" });
  cache.synchronize("scope", [second]);
  assert.equal(cache.get("first"), undefined);
  assert.equal(cache.get("second").makespan, "2");
  cache.synchronize("scope", [{ ...first, resultUrl: "/api/results/new" }, second]);
  assert.equal(cache.publish(token, "first", first.resultUrl, { makespan: "old" }), false);
  assert.equal(cache.publish(token, "first", "/api/results/new", { makespan: "3" }), true);
  assert.equal(cache.get("first").makespan, "3");
});

test("切换设备或组时清空旧上下文，切回也不接受旧任务", () => {
  for (const changed of ["device-2/group-1", "device-1/group-2"]) {
    const cache = createResultMetricCache();
    const key = "device-1/group-1";
    const source = { testId: "same", resultUrl: "/api/results/same" };
    const token = cache.synchronize(key, [source]);
    cache.publish(token, "same", source.resultUrl, { makespan: "1" });
    cache.synchronize(changed, [source]);
    assert.equal(cache.get("same"), undefined);
    assert.equal(cache.isCurrent(token), false);
    cache.synchronize(key, [source]);
    assert.equal(cache.publish(token, "same", source.resultUrl, { makespan: "stale" }), false);
  }
});

test("新增瓶颈指标期间保留已有列，部分分析返回空列也不抹掉数值", () => {
  const cache = createResultMetricCache();
  const source = { testId: "first", resultUrl: "/api/results/run-1" };
  const token = cache.synchronize("device/group", [source]);
  const existing = { throughput: "91.5", company_capacity_ratio: "1.16", makespan: "17245.29" };
  cache.publish(token, source.testId, source.resultUrl, existing);
  const metrics = ["throughput", "average_recompute_time", "company_capacity_ratio", "bottleneck_candidates", "makespan"];
  const current = cache.synchronize("device/group", [source]);
  /** 用生产投影生成表格与导出，覆盖轻量产能请求尚未返回的情况。 */
  const snapshot = () => {
    const metricValues = cache.get(source.testId);
    const row = { testId: "first", testName: "测试", status: "succeeded", metricValues,
      productionText: resultProductionText(undefined, metricValues, 78.6), recomputeText: "2.23",
      makespanText: "17245.29", logUrl: "", resultUrl: source.resultUrl, ganttUrl: "", errorText: "" };
    const page = projectResultTablePage([row], createResultTableState(), { scope: "device/group", selectedTestIds: null, expandedTestId: "" });
    return { markup: renderResultTable(page, "", metrics), csv: resultTableMetricsCsv([row], metrics) };
  };
  const before = snapshot();
  for (const value of ["91.5/78.6", "1.16", "17245.29"]) assert.ok(before.markup.includes(`>${value}</td>`));
  assert.ok(before.csv.includes("91.5/78.6,2.23,1.16,—,17245.29"));
  cache.publish(current, source.testId, source.resultUrl, { throughput: "—", company_capacity_ratio: "", bottleneck_candidates: "57.64", makespan: "—" });
  const after = snapshot();
  assert.ok(after.csv.includes("91.5/78.6,2.23,1.16,57.64,17245.29"));
  assert.ok(after.markup.includes(">57.64</td>"));
  // 较早的分析完成只补充有效指标，不能移除新增加的瓶颈指标。
  cache.publish(token, source.testId, source.resultUrl, { ...existing, bottleneck_candidates: "—" });
  assert.equal(cache.get(source.testId).bottleneck_candidates, "57.64");
});

test("资源指标缺失说明随制品隔离，重跑后不能复用旧原因", () => {
  const cache = createResultMetricCache();
  const token = cache.synchronize('scope', [{ testId: 'one', resultUrl: 'old' }]);
  cache.publish(token, 'one', 'old', { resource_capacity_attainment: '—' }, { resource_capacity_attainment: '样本不足' });
  assert.equal(cache.getDetails('one').resource_capacity_attainment, '样本不足');
  cache.synchronize('scope', [{ testId: 'one', resultUrl: 'new' }]);
  assert.equal(cache.getDetails('one'), undefined);
  assert.equal(cache.publish(token, 'one', 'old', {}, { resource_capacity_attainment: '旧值' }), false);
});

test("产能复用扩展分析，兼容轻量分析与缺失基线，不根据四舍五入的产能比反推", () => {
  for (const [analysis, metrics, baseline, expected] of [
    [undefined, { throughput: "91.5", company_capacity_ratio: "1.16" }, 78.6, "91.5/78.6"],
    [85.72, undefined, 66.9, "85.7/66.9"],
    [undefined, { throughput: "91.5" }, null, "91.5"],
    [91.5, { throughput: "—" }, 78.6, "91.5/78.6"],
    [undefined, { company_capacity_ratio: "1.16" }, null, "—"],
    [null, undefined, 78.6, "-/78.6"],
  ]) assert.equal(resultProductionText(analysis, metrics, baseline), expected);
});
