/** WAC 研究表单的结果口径、转义和查询状态，使用统一入口编译的当前 TypeScript。 */
const test = require("node:test");
const assert = require("node:assert/strict");
const {createVacuumCleaningQuery, renderVacuumCleaningComparison} = require(process.env.CT_THEORY_CAPACITY_TEST_BUILD);

/** 构造只用于前端显示契约的三腔比较响应，不调用调度求解器。 */
function studyResponse(processing = 20) {
  const cycle = {
    periodSeconds: 114, wafersPerPeriod: 2, secondsPerWafer: 57,
    suppressedRefills: 2, refillCount: 2, waitingCleanSwaps: 0,
    services: [{kind: "unload", pm: 1, due: true}], serviceStartSeconds: [0],
    sources: [{phases: [0, 0], delayUnloads: 0, skipMask: 3}],
    validation: {valid: true, checkedActions: 32, checkedBoundaries: [1, 2]},
    witness: {initial: [{cleanUntil: 21, processReady: null}], actions: [], processes: [], cleans: []},
  };
  return {
    parameters: {processing, cleaning: 100, threshold: 1, handling: 5, travel: 2},
    scope: ['<img src=x onerror="run()">'],
    rows: [1, 2, 3].map(chambers => ({
      chambers, baselineWph: 29.03, bestWph: 63.16, resourceUpperWph: 65.45, improvementPercent: 117.54,
      enumeration: {attempted: 5, uniqueWords: 4, complete: true, exhaustivePhases: true},
      baseline: cycle, best: cycle,
    })),
  };
}

/** 隔离浏览器表单所需的事件和 DOM 接点，便于主动控制网络响应先后。 */
function queryHarness(context) {
  const saved = {document: global.document, FormData: global.FormData, fetch: global.fetch};
  context.after(() => Object.assign(global, saved));
  const listeners = new Map();
  const values = new Map(Object.entries(studyResponse().parameters));
  const form = {reportValidity: () => true, addEventListener: (type, listener) => listeners.set(type, listener)};
  const button = {disabled: false};
  const status = {};
  const error = {hidden: true};
  const details = {};
  const picker = {value: "2", addEventListener: () => {}};
  const results = {hidden: true, querySelector: selector => selector === "select" ? picker : details};
  const controls = new Map([["form", form], ['button[type="submit"]', button], [".wac-status", status],
    [".wac-error", error], [".wac-results", results]]);
  const panel = {setAttribute: () => {}, querySelector: selector => controls.get(selector)};
  global.document = {createElement: () => panel};
  global.FormData = class { get(name) { return values.get(name); } };
  createVacuumCleaningQuery();
  return {
    button, error, results, details,
    submit: () => listeners.get("submit")({preventDefault: () => {}}),
    change: (name, value) => { values.set(name, value); listeners.get("input")(); },
  };
}

test("WAC 对比区分基线、候选最佳和资源上界，并转义服务说明", () => {
  const html = renderVacuumCleaningComparison(studyResponse());
  assert.match(html, /立即补片并等清洁/);
  assert.match(html, /允许跳过补片的族内最佳/);
  assert.match(html, /乐观资源上界/);
  assert.match(html, /29\.03[\s\S]*63\.16[\s\S]*65\.45/);
  assert.match(html, /&lt;img src=x onerror=&quot;run\(\)&quot;&gt;/);
  assert.doesNotMatch(html, /<img/);
});

test("修改参数隐藏旧结果，迟到的请求不能覆盖后来计算的结果", async context => {
  const ui = queryHarness(context);
  const requests = [];
  global.fetch = (url, options) => new Promise(resolve => requests.push({url, options, resolve}));
  const first = ui.submit();
  ui.change("processing", 60);
  assert.equal(ui.results.hidden, true);
  assert.equal(requests[0].options.signal.aborted, true);
  const second = ui.submit();
  assert.equal(new URL(requests[1].url, "http://localhost").searchParams.get("processing"), "60");
  requests[1].resolve({ok: true, json: async () => studyResponse(60)});
  await second;
  requests[0].resolve({ok: true, json: async () => studyResponse()});
  await first;
  assert.equal(ui.results.hidden, false);
  assert.match(ui.results.innerHTML, /每片加工（秒） 60/);
  assert.match(ui.details.innerHTML, /只卸片，启动 WAC/);
  ui.change("processing", 40);
  assert.equal(ui.results.hidden, true);
});

test("服务错误显示原因，重试成功后恢复表格", async context => {
  const ui = queryHarness(context);
  global.fetch = async () => ({ok: false, status: 400, json: async () => ({error: "参数超出范围"})});
  await ui.submit();
  assert.equal(ui.error.textContent, "参数超出范围");
  assert.equal(ui.error.hidden, false);
  assert.equal(ui.button.disabled, false);
  global.fetch = async () => ({ok: true, json: async () => studyResponse()});
  await ui.submit();
  assert.equal(ui.error.hidden, true);
  assert.equal(ui.results.hidden, false);
});
