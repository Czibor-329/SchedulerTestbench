/** 分析报告视图契约：指标各占一列，保留缺失状态与来自业务数据的安全文本。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const { renderTestGroupAnalysis } = require(process.env.CT_WORKSPACE_VISUALIZER_TEST_BUILD);

/** 构造仅包含被选指标的最小报告，未计算指标不应产生空列。 */
function report(selectedMetricIds, overrides = {}) {
  return {
    selectedMetricIds,
    cases: [{ name: 'test1', throughputPerHour: 90.7, averageRecomputeTimeMs: 1246.9, ...overrides }],
  };
}

test('一个或两个指标仍各占独立表头和数值列', () => {
  for (const metrics of [['throughput'], ['throughput', 'average_recompute_time']]) {
    const html = renderTestGroupAnalysis(report(metrics), '公司示例组');
    const header = html.match(/<thead>([\s\S]*?)<\/thead>/)[1];
    const body = html.match(/<tbody>([\s\S]*?)<\/tbody>/)[1];
    assert.equal((header.match(/<th scope="col"/g) || []).length, 3);
    assert.equal((body.match(/<td(?:\s|>)/g) || []).length, 2);
    assert.match(body, /90\.7 片\/h/);
    assert.match(body, /1\.25 s/);
  }
});

test('瓶颈列只显示主瓶颈利用率百分比，不带资源名称或候选数量', () => {
  const html = renderTestGroupAnalysis(report(['bottleneck_candidates'], {
    bottleneckResource: 'PM1', bottleneckCandidateCount: 2, bottleneckUtilization: 0.8523,
  }), '公司示例组');
  const header = html.match(/<thead>([\s\S]*?)<\/thead>/)[1];
  const body = html.match(/<tbody>([\s\S]*?)<\/tbody>/)[1];
  assert.match(header, /data-analysis-sort="3">瓶颈利用率/);
  assert.match(body, />85\.23%<\/td>/);
  assert.doesNotMatch(body, /PM1|候选/);
});

test('多指标报告保留缺失值、失败状态与测试名称的安全转义', () => {
  const html = renderTestGroupAnalysis(report(['throughput', 'average_recompute_time', 'validation'], {
    name: '<test>', throughputPerHour: null, averageRecomputeTimeMs: null,
    analysisStatus: 'failed', error: '<未计算>',
  }), '<测试组>');
  assert.match(html, /&lt;test&gt;/);
  assert.match(html, /&lt;测试组&gt;/);
  assert.match(html, /&lt;未计算&gt;/);
  assert.equal((html.match(/<td[^>]*>—<\/td>/g) || []).length, 2);
  assert.match(html, /scope="row"/);
  assert.match(html, /aria-label="逐测试分析报告，可横向滚动"/);
});

test('资源达成率说明观测范围、超界和缺失原因并安全转义', () => {
  for (const [ratio, status, detail] of [[1.1, 'window-exceeds-bound', '<有限窗口>'], [null, 'unavailable', '<样本不足>']]) {
    const html = renderTestGroupAnalysis(report(['resource_capacity_upper_bound', 'resource_capacity_attainment'], {
      resourceCapacity: { upperBoundWph: 100, attainmentRatio: ratio, status, detail, limitingResources: ['PM1'] },
    }), '测试组');
    assert.match(html, /资源产能上界/);
    assert.match(html, /100\.0 片\/h/);
    assert.ok(html.includes(detail.replace('<', '&lt;').replace('>', '&gt;')));
    if (ratio !== null) assert.match(html, /110\.00% · 窗口超界/);
    else assert.match(html, />—<\/td>/);
  }
});
