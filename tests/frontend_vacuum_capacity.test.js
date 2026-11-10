/** 真空侧教学模型：手算值、容量与工艺轨迹、资源界及非法参数契约；仅使用当前 TS 临时构建。 */
const test = require("node:test");
const assert = require("node:assert/strict");
const {calculateVacuumCapacity, buildVacuumWitness, VACUUM_ROUTES, renderVacuumCurve} = require(process.env.CT_THEORY_CAPACITY_TEST_BUILD);
const defaults = {firstProcess: 40, secondProcess: 40, handling: 2, travel: 2};

/** 用绝对误差核对手算的秒数，不依赖格式化后的文本。 */
function close(actual, expected) { assert.ok(Math.abs(actual - expected) < 1e-8, `${actual} != ${expected}`); }

test("四种路线的代表手算与非对称混合工序", () => {
  for (const [route, period, round] of [["single", 44, 12], ["parallel", 44 / 3, 12], ["serial", 44, 18], ["mixed", 44, 18]]) {
    const result = calculateVacuumCapacity({...defaults, route});
    close(result.period, period); close(result.robotRound, round);
    assert.equal(result.provenOptimal, true);
  }
  close(calculateVacuumCapacity({...defaults, route: "mixed", firstProcess: 20, secondProcess: 60}).wph, 112.5);
  close(calculateVacuumCapacity({...defaults, route: "serial", firstProcess: 20, secondProcess: 60}).wph, 56.25);
});

test("零工艺保留机械手动作，循环产能与全局资源上界不混同", () => {
  for (const route of ["single", "parallel"]) {
    const result = calculateVacuumCapacity({...defaults, route, firstProcess: 0});
    close(result.wph, 300); close(result.upperWph, 450);
    assert.equal(result.provenOptimal, false);
  }
  const tied = calculateVacuumCapacity({...defaults, route: "single", firstProcess: 8});
  assert.deepEqual(tied.limiting, ["机械手搬运", "第 1 工序"]);
});

test("多轮见证逐腔检查加工就绪、单槽占用、路线阶段及双臂容量", () => {
  // 具名工艺覆盖零加工、长加工和两种不对称；轨迹检查不重新抄写节拍公式。
  const cases = [{name: "零加工", firstProcess: 0, secondProcess: 0},
    {name: "对称长加工", firstProcess: 200, secondProcess: 200},
    {name: "首段慢", firstProcess: 80, secondProcess: 3},
    {name: "后段慢", firstProcess: 3, secondProcess: 80}];
  for (const route of Object.keys(VACUUM_ROUTES)) for (const values of cases) {
    const {name, ...times} = values;
    const parameters = {...defaults, route, ...times};
    const rounds = buildVacuumWitness(parameters, 18);
    const chambers = new Map();
    let robotAvailable = 0;
    const finalStage = VACUUM_ROUTES[route].chambers.length;
    let carriedStage = finalStage; // 合法稳态初值：手持上一轮成品，各腔有已完成该段的旧片。
    for (const round of rounds) {
      assert.ok(round.start >= robotAvailable - 1e-8, name);
      assert.equal(carriedStage, finalStage);
      carriedStage = 0; // B 放回成品，再取新片。
      let previousEnd = round.services[0].end;
      for (const service of round.services.slice(1)) {
        assert.ok(service.start >= previousEnd + parameters.travel - 1e-8);
        const old = chambers.get(service.station) ?? {ready: 0, stage: service.stage};
        assert.ok(service.start >= old.ready - 1e-8, `${route}/${name}/${service.station}`);
        assert.equal(carriedStage + 1, service.stage, "每片必须逐工序访问");
        const hands = [carriedStage, old.stage]; // 空臂取旧片后占两手。
        assert.equal(hands.length, 2);
        chambers.set(service.station, {ready: service.ready, stage: hands.shift() + 1});
        carriedStage = hands[0];
        previousEnd = service.end;
      }
      assert.ok(round.finish >= previousEnd + parameters.travel - 1e-8);
      robotAvailable = round.finish;
    }
  }
});

test("工艺变长不会提高产能，零转位时四路线达到资源界", () => {
  for (const route of Object.keys(VACUUM_ROUTES)) {
    let previous = Infinity;
    for (const process of [0, 8, 14, 32, 40, 100, 240]) {
      const result = calculateVacuumCapacity({...defaults, route, firstProcess: process, secondProcess: process});
      assert.ok(result.wph <= previous + 1e-8);
      assert.ok(result.wph <= result.upperWph + 1e-8);
      previous = result.wph;
      assert.equal(calculateVacuumCapacity({...defaults, route, firstProcess: process, travel: 0}).provenOptimal, true);
    }
  }
});

test("非法模型输入与见证规模明确拒绝，曲线同时提供两种口径及可访问读数", () => {
  for (const patch of [{route: "unknown"}, {route: "__proto__"}, {handling: 0}, {travel: -1}, {firstProcess: Infinity}, {secondProcess: NaN}]) {
    assert.throws(() => calculateVacuumCapacity({...defaults, route: "single", ...patch}));
  }
  assert.throws(() => buildVacuumWitness({...defaults, route: "single"}, 1.5));
  const html = renderVacuumCurve({...defaults, route: "single"}, true);
  assert.match(html, /role="img"/);
  assert.match(html, /81.82/);
  assert.match(html, /资源上界/);
  assert.doesNotMatch(html, /NaN|Infinity/);
});
