/** 研究页契约：按设备查询、竞态隔离、错误恢复与结果转义。 */
const test = require("node:test");
const assert = require("node:assert/strict");
const {createLoadlockCapacityStudy, renderLoadlockStudyRows} = require(process.env.CT_THEORY_CAPACITY_TEST_BUILD);

/** 构造查询区域的最小 DOM；动画由浏览器验收。 */
function fixture() {
  const elements = new Map();
  class Element {
    constructor() { this.value = ""; this.listeners = {}; }
    addEventListener(type, fn) { this.listeners[type] = fn; }
    replaceChildren(...items) { this.value = items[0]?.value ?? ""; }
    async fire(type) { this.listeners[type]?.({}); await new Promise(resolve => setImmediate(resolve)); }
  }
  globalThis.Option = class { constructor(text, value) { this.text = text; this.value = value; } };
  globalThis.MutationObserver = class { observe() {} disconnect() {} };
  const root = {classList: {contains: () => true}, setAttribute() {}, querySelector(id) {
    if (id === "#studyMotion") return null;
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  }};
  const data = {rows: [], members_per_unit: 1, channels: [{number: 1, name: "LA"}]};
  return {root, data};
}

test("真空锁上界表按策略归并选锁配置，并保留数值和不可用原因", () => {
  const html = renderLoadlockStudyRows([
    {code: "F1", batch: 1, status: "bounded", upper_wph: 90, limiting_channels: [1]},
    {code: "F2", batch: 1, status: "bounded", upper_wph: 80, limiting_channels: [2]},
    {code: "X1/2", batch: 1, status: "bounded", upper_wph: 160, limiting_channels: [2]},
    {code: "D1→2", batch: 1, status: "bounded", upper_wph: 90, limiting_channels: [2]},
    {code: "D2→1", batch: 1, status: "bounded", upper_wph: 85, limiting_channels: [2]},
    {code: "<script>", batch: 2, status: "unsupported", reason: "<锁容量不足>"},
  ]);
  assert.match(html, /rowspan="2">F 固定同锁/);
  assert.match(html, /R、X 两种轮换/);
  assert.match(html, /rowspan="2">D 固定分工/);
  assert.match(html, /锁 1 进，锁 2 出/);
  assert.match(html, /锁 2 进，锁 1 出/);
  assert.match(html, /90.00/);
  assert.match(html, /&lt;锁容量不足&gt;/);
  assert.match(html, /&lt;script&gt;/);
  assert.doesNotMatch(html, /<script>/);
});

test("打开只读设备目录，切换设备后丢弃迟到响应，失败可重试", async () => {
  const {root, data} = fixture();
  const pending = [];
  const view = createLoadlockCapacityStudy({
    root, listDevices: async () => [{id: "a", name: "设备 A"}, {id: "b", name: "设备 B"}],
    requestStudy: (id) => new Promise((resolve, reject) => pending.push({id, resolve, reject})),
  });
  try {
    view.initialize(); await new Promise(resolve => setImmediate(resolve));
    assert.equal(pending.length, 0);
    const button = root.querySelector("#theoryCapacityApply");
    const device = root.querySelector("#theoryCapacityDevice");
    await button.fire("click");
    device.value = "b"; await device.fire("change");
    await button.fire("click");
    assert.deepEqual(pending.map(entry => entry.id), ["a", "b"]);
    pending[1].resolve({
      ...data,
      channels: [{number: 1, name: "LB"}, {number: 2, name: "LC"}],
      rows: [
        {code: "F1", batch: 1, status: "bounded", upper_wph: 90},
        {code: "F1", batch: 2, status: "bounded", upper_wph: 150},
        {code: "F2", batch: 1, status: "bounded", upper_wph: 36},
        {code: "X1/2", batch: 1, status: "bounded", upper_wph: 72},
        {code: "D1→2", batch: 1, status: "bounded", upper_wph: 37},
      ],
    });
    await new Promise(resolve => setImmediate(resolve));
    pending[0].resolve(data);
    await new Promise(resolve => setImmediate(resolve));
    assert.match(root.querySelector("#studyResultContext").textContent, /LB/);
    const analysis = root.querySelector("#studyResultAnalysis");
    assert.match(analysis.innerHTML, /72\.00 片\/小时，低于只用较快的锁/);
    assert.match(analysis.innerHTML, /D 选锁 1 进、锁 2 出时，每批一单元的上界为 37\.00/);
    assert.match(analysis.innerHTML, /90\.00 片\/小时变为 150\.00 片\/小时/);
    await button.fire("click"); pending[2].reject(new Error("锁缺少计时"));
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(root.querySelector("#studyResults").hidden, true);
    assert.match(root.querySelector("#theoryCapacityNotice").textContent, /锁缺少计时/);
    await button.fire("click"); pending[3].resolve(data);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(root.querySelector("#studyResults").hidden, false);
    assert.equal(analysis.innerHTML, "");
  } finally {
    view.destroy();
    for (const name of ["Option", "MutationObserver"]) delete globalThis[name];
  }
});
