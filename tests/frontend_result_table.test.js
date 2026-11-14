/** 结果表格分页边界、运行选择隔离、轮询保页与可访问操作契约。 */
"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {
  renderRunningProgress,
  createResultTable,
  createResultTableState,
  projectResultTablePage,
  renderResultTable,
  resultTableMetricsCsv,
  RESULT_TAG_GROUPS,
  RESULT_METRICS,
} = require(process.env.CT_RESULT_TABLE_TEST_BUILD);

test("首页仅提供指定指标，算法总耗时以秒标注和导出", () => {
  assert.deepEqual(RESULT_METRICS.map(metric => metric.id), ["throughput", "average_recompute_time", "company_capacity_ratio", "resource_capacity_upper_bound", "resource_capacity_attainment", "bottleneck_candidates", "makespan", "cpu_time"]);
  const page = projectResultTablePage(results(1), createResultTableState(), context());
  const markup = renderResultTable(page, "", RESULT_METRICS.map(metric => metric.id));
  assert.match(markup, /title="单位：s">算法总耗时<\/th>/);
  assert.match(resultTableMetricsCsv(results(1), ["cpu_time"]), /算法总耗时（s）/);
});

/** 建立确定的轻量结果，只包含表格展示需要的字段。 */
function results(count) {
  return Array.from({ length: count }, (_, index) => ({
    testId: `test-${index + 1}`, testName: `测试 ${index + 1}`, status: "not-run",
    productionText: "—", recomputeText: "—", makespanText: "—", logUrl: "", logFileName: "日志.json",
    resultUrl: "", ganttUrl: "", errorText: "",
  }));
}

/** 建立包含稳定设备/组身份的显示上下文。 */
function context(selectedTestIds = null, scope = "device-1/group-1") {
  return { scope, selectedTestIds, expandedTestId: "" };
}

test("未出指标时单元格留白，已有产能和零重算时间正常显示", () => {
  const rows = [
    { ...results(1)[0], productionText: "-/87.0" },
    { ...results(1)[0], testId: "ready", status: "succeeded", productionText: "97.3/88.0", recomputeText: "0.00" },
  ];
  const markup = renderResultTable(projectResultTablePage(rows, createResultTableState(), context()), "");
  assert.equal((markup.match(/<td class="result-table-number is-empty"><\/td>/g) || []).length, 2);
  assert.doesNotMatch(markup, /-\/87\.0/);
  assert.match(markup, /<td class="result-table-number">97\.3\/88\.0<\/td>/);
  assert.match(markup, /<td class="result-table-number">0\.00<\/td>/);
});

test("资源指标不可用时留白并保留具体原因", () => {
  const rows = [{ ...results(1)[0], status: "succeeded", metricValues: { resource_capacity_upper_bound: "160.1" },
    metricDetails: { resource_capacity_attainment: '产品组合不同，<暂不计算>' } }];
  const markup = renderResultTable(projectResultTablePage(rows, createResultTableState(), context()), "",
    ["resource_capacity_upper_bound", "resource_capacity_attainment"]);
  assert.match(markup, /<td class="result-table-number">160\.1<\/td>/);
  assert.match(markup, /title="产品组合不同，&lt;暂不计算&gt;"><\/td>/);
});

test("空表、整页与末页的范围正确，越界页码被夹到有效范围", () => {
  const empty = projectResultTablePage([], createResultTableState(), context());
  assert.deepEqual([empty.total, empty.pageCount, empty.start, empty.end], [0, 1, 0, 0]);
  const first = projectResultTablePage(results(21), createResultTableState(), context());
  assert.deepEqual([first.rows.length, first.start, first.end, first.pageCount], [10, 1, 10, 3]);
  const last = projectResultTablePage(results(21), { ...first.state, page: 99 }, context());
  assert.deepEqual([last.state.page, last.rows.length, last.start, last.end], [3, 1, 21, 21]);
  const negative = projectResultTablePage(results(20), { ...first.state, page: -4 }, context());
  assert.equal(negative.state.page, 1);
  const invalid = projectResultTablePage(results(20), { ...first.state, page: NaN, pageSize: 0 }, context());
  assert.deepEqual([invalid.state.page, invalid.state.pageSize], [1, 10]);
});

test("翻页只投影结果，跨页选择和原始结果顺序不被修改", () => {
  const rows = Object.freeze(results(31).map(Object.freeze));
  const selected = new Set(rows.filter((_, index) => index !== 2).map(row => row.testId));
  const originalSelection = [...selected];
  const first = projectResultTablePage(rows, createResultTableState(), context(selected));
  const second = projectResultTablePage(rows, { ...first.state, page: 2 }, context(selected));
  assert.equal(second.total, 30);
  assert.equal(second.rows[0].testId, "test-12");
  assert.deepEqual([...selected], originalSelection);
  assert.equal(selected.has("test-31"), true, "未显示的测试仍属于运行选择");
  assert.equal(rows[0].testId, "test-1");
});

test("轮询与选择集合重建保持当前页，切设备/组/筛选回到第一页", () => {
  const rows = results(35);
  const selected = new Set(rows.map(row => row.testId));
  const first = projectResultTablePage(rows, createResultTableState(), context(selected));
  const state = { ...first.state, page: 3 };
  const changedStatus = rows.map(row => ({ ...row, status: "succeeded" }));
  const poll = projectResultTablePage(changedStatus, state, context(new Set([...selected].reverse())));
  assert.equal(poll.state.page, 3);
  assert.equal(poll.rows[0].testId, "test-21");
  assert.equal(poll.rows[0].status, "succeeded");
  for (const scope of ["device-2/group-1", "device-1/group-2"]) {
    assert.equal(projectResultTablePage(rows, state, context(selected, scope)).state.page, 1);
  }
  const filtered = projectResultTablePage(rows, state, context(new Set(["test-21"])));
  assert.deepEqual([filtered.state.page, filtered.total, filtered.rows[0].testId], [1, 1, "test-21"]);
  const shrunk = projectResultTablePage(rows.slice(0, 12), state, context(selected));
  assert.equal(shrunk.state.page, 2, "同一选择的数据减少时夹到末页");
});

test("表格保留表头和原生行语义，提供键盘详情、运行和结果入口", () => {
  const row = { ...results(1)[0], testName: '测试 <A> "一"', status: "failed", productionText: "18.5/20.0", recomputeText: "3.20", makespanText: "12.34",
    logUrl: "/api/logs/result", resultUrl: "/api/results/result", ganttUrl: "/movelist_gantt_viewer.html?src=result", errorText: "失败" };
  const page = projectResultTablePage([row], createResultTableState(), context());
  const markup = renderResultTable(page, row.testId);
  assert.match(markup, /<table\b/);
  for (const header of ["测试名称", "状态", "产能", "平均重算", "操作"]) assert.ok(markup.includes(header));
  assert.doesNotMatch(markup, /产能<span>|平均重算<span>|Makespan<span>/, "表头不得拼写单位");
  assert.match(markup, /title="单位：片\/h">产能<\/th>/);
  assert.match(markup, /title="单位：s">平均重算<\/th>/);
  assert.doesNotMatch(markup, /Makespan/);
  assert.match(markup, /aria-label="操作"><\/th>/);
  assert.match(markup, /<td class="result-table-number">18\.5\/20\.0<\/td>/);
  assert.match(markup, /<tr[^>]+data-batch-test-card="test-1">/);
  assert.doesNotMatch(markup, /<tr[^>]+(?:role="button"|tabindex=)/);
  assert.match(markup, /data-result-table-details="test-1" aria-expanded="true" aria-controls="batchTestDetails"/);
  assert.match(markup, /data-result-table-run="test-1"/);
  assert.match(markup, /data-playback-result="\/api\/results\/result"/);
  assert.match(markup, /<button[^>]+data-gantt-result="\/movelist_gantt_viewer\.html\?src=result"/);
  assert.match(markup, /data-batch-error="test-1"/);
  assert.match(markup, /download="日志.json"/);
  assert.ok(markup.includes("18.5/20.0"));
  assert.ok(markup.includes("3.20"));
  assert.ok(!markup.includes("12.34"));
  assert.ok(markup.includes("测试 &lt;A&gt; &quot;一&quot;"));
  assert.doesNotMatch(markup, /测试 <A>/);
  const injected = renderResultTable({ ...page, rows: [{ ...row, logUrl: "javascript:alert(1)", ganttUrl: "//remote.test/" }] });
  assert.doesNotMatch(injected, /javascript:|remote\.test/);
});

/** 取出带指定数据属性的行操作按钮，用于断言按钮只承载图标与可访问名称。 */
function actionButton(markup, attribute) {
  const match = new RegExp(`<button[^>]*\\b${attribute}="test-1"[^>]*>([\\s\\S]*?)</button>`).exec(markup);
  assert.ok(match, `结果行必须包含 ${attribute} 按钮`);
  return { markup: match[0], inner: match[1] };
}

test("行操作按钮不带文字，只显示图标并提供可访问名称", () => {
  const row = { ...results(1)[0], status: "succeeded", productionText: "18.5", recomputeText: "3.20", makespanText: "12.34" };
  const page = projectResultTablePage([row], createResultTableState(), context());
  const markup = renderResultTable(page, "");
  const attributes = [
    ["data-result-table-details", "查看 测试 1 的详情"],
    ["data-result-table-run", "运行 测试 1"],
    ["data-result-table-more", "测试 1 的更多操作"],
  ];
  for (const [attribute, label] of attributes) {
    const button = actionButton(markup, attribute);
    assert.match(button.inner, /^<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true" focusable="false">[\s\S]*<\/svg>$/);
    assert.doesNotMatch(button.inner, /[\u4e00-\u9fa5]/, `${attribute} 按钮不得包含可见文字`);
    assert.ok(button.markup.includes(`aria-label="${label}"`), `${attribute} 按钮必须提供可访问名称`);
    assert.match(button.markup, /title="[^"]+"/, `${attribute} 按钮必须提供悬浮提示`);
  }
  const expanded = actionButton(renderResultTable(page, "test-1"), "data-result-table-details");
  assert.notEqual(expanded.inner, actionButton(markup, "data-result-table-details").inner, "展开状态使用收起图标");
});

test("指标 CSV 导出三项指标，缺失值保留占位并转义文本", () => {
  const rows = [
    { ...results(1)[0], testId: "t1", testName: '测试 "一"', status: "succeeded", productionText: "18.5/20.0", recomputeText: "3.20", makespanText: "412.55" },
    { ...results(1)[0], testId: "t2", testName: "test2", status: "queued" },
  ];
  const lines = resultTableMetricsCsv(rows).split("\r\n");
  assert.equal(lines[0], "测试名称,状态,产能（片/h）,平均重算（s）,Makespan（s）");
  assert.equal(lines[1], '"测试 ""一""",成功,18.5/20.0,3.20,412.55');
  assert.equal(lines[2], "test2,等待中,—,—,—");
});

test("指标 CSV 导出当前筛选范围，不受分页影响", () => {
  const container = tableContainer();
  const controller = createResultTable(container, { showDetails() {}, runTest() {} });
  const rows = results(25).map((row, index) => ({ ...row, status: "succeeded", productionText: String(index + 1) }));
  controller.update(rows, context(new Set(["test-3", "test-4"])));
  const lines = controller.metricsCsv().split("\r\n");
  assert.equal(lines.length, 3, "只导出当前筛选范围内的测试");
  assert.ok(lines[1].startsWith("测试 3,"));
  assert.ok(!controller.metricsCsv().includes("测试 5"));
  controller.dispose();
});

/** 最小事件容器只模拟分页边界，避免测试依赖真实浏览器或旧构建文件。 */
function tableContainer() {
  const listeners = new Map();
  let html = "";
  let writes = 0;
  return {
    get innerHTML() { return html; },
    set innerHTML(value) { html = value; writes += 1; },
    get writes() { return writes; },
    contains() { return true; },
    querySelector() { return { focus() {} }; },
    querySelectorAll() { return []; },
    addEventListener(name, handler) { listeners.set(name, handler); },
    removeEventListener(name) { listeners.delete(name); },
    emit(name, event) { listeners.get(name)?.(event); },
    dispatch(name, dataset, value = "") {
      let stopped = false;
      const control = { dataset, value, disabled: false };
      listeners.get(name)?.({ target: { closest: selector => selector.includes("[data-result-table-menu]") ? null : control }, stopPropagation() { stopped = true; } });
      return stopped;
    },
  };
}

test("分页控制器隔离行操作、保留轮询页码，每页固定 10 项", () => {
  const container = tableContainer();
  const details = [];
  const runs = [];
  const controller = createResultTable(container, { showDetails: id => details.push(id), runTest: id => runs.push(id) });
  const rows = results(60);
  const selected = new Set(rows.map(row => row.testId));
  controller.update(rows, context(selected));
  const initialWrites = container.writes;
  controller.update(rows, context(selected));
  assert.equal(container.writes, initialWrites, "未变化的轮询不重建DOM");
  assert.equal(container.dispatch("click", { resultTablePage: "3" }), true);
  controller.update(rows.map(row => ({ ...row, status: "succeeded" })), context(selected));
  assert.match(container.innerHTML, /第 21–30 条，共 60 条/);
  assert.equal(container.dispatch("click", { resultTableDetails: "test-22" }), true);
  assert.equal(container.dispatch("click", { resultTableRun: "test-22" }), true);
  assert.deepEqual(details, ["test-22"]);
  assert.deepEqual(runs, ["test-22"]);
  assert.match(container.innerHTML, /data-result-table-size/, "分页底栏提供模板的每页条数选择");
  assert.match(container.innerHTML, /第 21–30 条，共 60 条/);
  assert.equal(selected.size, 60);
  controller.dispose();
});

test("更多菜单使用顶层浮层，轮询保留操作焦点，Escape返回触发按钮", () => {
  const container = tableContainer();
  const document = { activeElement: null, defaultView: { innerWidth: 1440, innerHeight: 900 } };
  const attributes = new Map([["aria-controls", "result-menu"]]);
  const moreButton = {
    dataset: { resultTableMore: "test-1" }, disabled: false,
    getAttribute: name => attributes.get(name), setAttribute: (name, value) => attributes.set(name, value),
    getBoundingClientRect: () => ({ top: 780, bottom: 820, right: 1000 }),
    focus() { document.activeElement = this; },
  };
  const playback = {
    dataset: { resultTableMenuAction: "playback" },
    closest() { return null; },
    focus() { document.activeElement = this; },
  };
  const menu = {
    style: {}, offsetWidth: 180, offsetHeight: 160, opened: false,
    showPopover() { this.opened = true; }, hidePopover() { this.opened = false; },
    matches() { return this.opened; }, contains: element => element === playback,
    querySelector: () => playback, querySelectorAll: () => [playback],
  };
  document.getElementById = () => menu;
  container.ownerDocument = document;
  container.querySelectorAll = () => [moreButton];
  const controller = createResultTable(container, { showDetails() {}, runTest() {} });
  const rows = results(1);
  controller.update(rows, context());
  let stopped = false;
  container.emit("click", {
    target: { closest: selector => selector.startsWith("[data-result-table-menu]") ? null : moreButton },
    stopPropagation() { stopped = true; },
  });
  assert.equal(stopped, true);
  assert.equal(menu.opened, true);
  assert.equal(attributes.get("aria-expanded"), "true");
  assert.equal(document.activeElement, playback);
  assert.equal(menu.style.top, "614px", "靠近视口底部时向上展开菜单");
  controller.update([{ ...rows[0], productionText: "20.0" }], context());
  assert.equal(menu.opened, true);
  assert.equal(document.activeElement, playback, "轮询重绘仍保持菜单操作焦点");
  container.emit("keydown", { target: playback, key: "Escape", preventDefault() {}, stopPropagation() {} });
  assert.equal(menu.opened, false);
  assert.equal(attributes.get("aria-expanded"), "false");
  assert.equal(document.activeElement, moreButton);
  controller.dispose();
});


test("名称搜索与多个状态组合，只匹配测试名称且不改变运行选择", () => {
  const rows = results(4).map((row, index) => ({ ...row, testName: ["Alpha", "ALPHABET", "Beta", "Alpha failed"][index], status: ["succeeded", "running", "succeeded", "failed"][index] }));
  const selected = new Set(["test-1", "test-2", "test-3"]);
  const page = projectResultTablePage(rows, { ...createResultTableState(), search: " ALPHA ", statuses: ["succeeded", "running"] }, context(selected));
  assert.deepEqual(page.rows.map(row => row.testId), ["test-1", "test-2"]);
  assert.equal(selected.size, 3);
  const noIdMatch = projectResultTablePage(rows, { ...createResultTableState(), search: "test-1" }, context());
  assert.equal(noIdMatch.total, 0);
  assert.match(renderResultTable(noIdMatch), /没有匹配的测试/);
});

test("筛选变更回第一页，状态轮询夹到有效页且清空条件恢复列表", () => {
  const rows = results(25).map(row => ({ ...row, status: "running" }));
  const first = projectResultTablePage(rows, createResultTableState(), context());
  const filtered = projectResultTablePage(rows, { ...first.state, page: 3, statuses: ["running"] }, context());
  assert.equal(filtered.state.page, 1);
  const polled = projectResultTablePage(rows.map((row, i) => ({ ...row, status: i < 3 ? "running" : "succeeded" })), { ...filtered.state, page: 2 }, context());
  assert.equal(polled.total, 3);
  assert.equal(polled.state.page, 1);
  const restored = projectResultTablePage(rows, { ...polled.state, statuses: [], search: "" }, context());
  assert.equal(restored.total, 25);
});

test("控制器轮询保留搜索条件，显示筛选不改变 CSV 导出范围", () => {
  const container = tableContainer();
  const controller = createResultTable(container, { showDetails() {}, runTest() {} });
  const rows = results(3);
  controller.update(rows, context());
  controller.setFilters("测试 2", ["succeeded"]);
  assert.match(container.innerHTML, /没有匹配的测试/);
  controller.update(rows.map(row => ({ ...row, status: "succeeded" })), context());
  assert.match(container.innerHTML, /第 1–1 条，共 1 条/);
  assert.equal(controller.metricsCsv().split("\r\n").length, 4);
  controller.setFilters("", []);
  assert.match(container.innerHTML, /共 3 条/);
  controller.dispose();
});


test("模板分页提供五种条数、首末页箭头，修改条数保留首行位置与运行选择", () => {
  const container = tableContainer();
  const controller = createResultTable(container, { showDetails() {}, runTest() {} });
  const rows = results(123);
  const selected = new Set(rows.map(row => row.testId));
  controller.update(rows, context(selected));
  assert.match(container.innerHTML, /第 1 页，共 13 页/);
  for (const size of [10, 20, 30, 40, 50]) assert.ok(container.innerHTML.includes(`value="${size}"`));
  for (const label of ["首页", "上一页", "下一页", "末页"]) assert.ok(container.innerHTML.includes(`aria-label="${label}"`));
  container.dispatch("click", { resultTablePage: "4" });
  container.dispatch("change", { resultTableSize: "" }, "20");
  assert.match(container.innerHTML, /第 2 页，共 7 页/);
  assert.match(container.innerHTML, /第 21–40 条，共 123 条/);
  assert.equal(selected.size, 123);
  assert.equal(controller.metricsCsv().split("\r\n").length, 124);
  controller.update(rows, context(selected));
  assert.match(container.innerHTML, /第 2 页，共 7 页/);
  controller.dispose();
});

test("运行状态只显示圆环和运行中，保留进度无障碍值", () => {
  for (const stage of ["recomputing", "validating", "saving"]) {
    const markup = renderRunningProgress({ ...results(1)[0], progress: 120, progressStage: stage, completedRecomputes: 3 });
    assert.match(markup, /aria-valuenow="99"/);
    assert.match(markup, /<span>运行中<\/span>/);
    assert.doesNotMatch(markup, /重算|校验|保存|%|<small/);
  }
});

test("三类标签覆盖所有选项，同类多选取并集、跨类与搜索状态取交集", () => {
  const expectedGroups = [
    ["双向双通道", "单向双通道", "双向单通道"],
    ["preclean", "endclean", "noclean", "dummy", "dummywac"],
    ["单节点", "并行", "串行", "混合", "重入"],
  ];
  assert.deepEqual(RESULT_TAG_GROUPS.map(group => group.options.map(([, label]) => label)), expectedGroups);
  const rows = results(5).map((row, index) => ({ ...row, status: "succeeded", tags: [
    ["shared-bidirectional", "preclean", "parallel"],
    ["dedicated-entry-exit", "dummywac", "serial"],
    ["shared-bidirectional", "dummy", "parallel"],
    ["single-bidirectional", "noclean", "single-node"],
    ["shared-bidirectional", "preclean", "serial"],
  ][index] }));
  const selected = new Set(rows.map(row => row.testId));
  const cases = [
    { tags: [], ids: [1, 2, 3, 4, 5] },
    { tags: ["preclean", "dummy"], ids: [1, 3, 5] },
    { tags: ["shared-bidirectional", "preclean", "dummy", "parallel"], ids: [1, 3] },
    { tags: ["dummy"], ids: [3] },
    { tags: ["dummywac"], ids: [2] },
    { tags: ["noclean"], ids: [4] },
    { tags: ["preclean"], search: "测试 5", statuses: ["succeeded"], ids: [5] },
    { tags: ["preclean"], statuses: ["failed"], ids: [] },
  ];
  for (const { ids, ...filters } of cases) {
    const page = projectResultTablePage(rows, { ...createResultTableState(), ...filters }, context(selected));
    assert.deepEqual(page.rows.map(row => row.testId), ids.map(id => `test-${id}`), JSON.stringify(filters));
  }
  assert.equal(selected.size, 5);
  assert.equal(projectResultTablePage(results(1), { ...createResultTableState(), tags: ["noclean"] }, context()).total, 0, "未加载标签不能猜测无清洁");
});

test("标签改变回首页，轮询保留标签和页码，清空标签恢复列表与独立导出", () => {
  const rows = results(25).map(row => ({ ...row, tags: ["parallel"] }));
  const first = projectResultTablePage(rows, createResultTableState(), context());
  const filtered = projectResultTablePage(rows, { ...first.state, page: 3, tags: ["parallel"] }, context());
  assert.equal(filtered.state.page, 1);
  const poll = projectResultTablePage(rows, { ...filtered.state, page: 2 }, context());
  assert.equal(poll.state.page, 2);
  const changed = projectResultTablePage(rows, { ...poll.state, tags: ["serial"] }, context());
  assert.equal(changed.total, 0);
  const container = tableContainer();
  const controller = createResultTable(container, { showDetails() {}, runTest() {} });
  controller.update(rows, context());
  controller.setFilters("", [], ["serial"]);
  assert.match(container.innerHTML, /没有匹配的测试/);
  controller.update(rows.map(row => ({ ...row, status: "succeeded" })), context());
  assert.match(container.innerHTML, /没有匹配的测试/);
  assert.equal(controller.metricsCsv().split("\r\n").length, 26);
  controller.setFilters("", [], []);
  assert.match(container.innerHTML, /共 25 条/);
  controller.dispose();
});


test("结果表和 CSV 按所选指标显示，并保留状态", () => {
  const row = { ...results(1)[0], metricValues: { makespan: "12.34", company_capacity_ratio: "0.90" } };
  const page = projectResultTablePage([row], createResultTableState(), context());
  const columns = ["makespan", "company_capacity_ratio"];
  const markup = renderResultTable(page, "", columns);
  assert.match(markup, />状态<\/th>/);
  assert.match(markup, />Makespan<\/th>/);
  assert.match(markup, />12\.34<\/td>/);
  assert.doesNotMatch(markup, />产能<\/th>/);
  const csv = resultTableMetricsCsv([row], columns);
  assert.match(csv, /Makespan（s）/);
  assert.match(csv, /0\.90/);
  assert.doesNotMatch(csv, /平均重算/);
});


test("批量运行取得全部筛选交集，跨页保持范围，空结果不回退全组", () => {
  const controller = createResultTable(tableContainer(), { showDetails() {}, runTest() {} });
  const rows = results(35).map((row, index) => ({ ...row, status: index < 30 ? "not-run" : "failed", tags: [index < 28 ? "serial" : "parallel"] }));
  controller.update(rows, context(new Set(rows.slice(2).map(row => row.testId))));
  controller.setFilters("测试", ["not-run"], ["serial"]);
  assert.deepEqual(controller.matchingTestIds(), rows.slice(2, 28).map(row => row.testId));
  controller.setFilters("不存在", [], []);
  assert.deepEqual(controller.matchingTestIds(), []);
  controller.setFilters("", [], []);
  assert.equal(controller.matchingTestIds().length, 33);
  controller.dispose();
});
