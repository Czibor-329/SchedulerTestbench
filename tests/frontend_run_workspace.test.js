/** 运行首页的策略展示与草稿决策；输入为最小领域数据，不访问主数据。 */
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createTestCreationCoordinator, resolveTestDraft, runStrategyDisplayName, visibleRunStrategies } = require(process.env.CT_RUN_WORKSPACE_TEST_BUILD);

test("运行首页展示全部发现的算法，保留原策略标识和可用状态", () => {
  const cycle = { strategy: "cycle", name: "Cycle", available: true, defaultOptions: { loadLockCapacity: 2 } };
  const gurobi = { strategy: "other_alg:GurobiMILP", name: "GurobiMILP", available: true };
  const external = { strategy: "other_alg:Solo25", name: "Solo25", available: true };
  const unavailable = { ...cycle, available: false, unavailableReason: "未安装" };
  assert.deepEqual(visibleRunStrategies([external, cycle, gurobi]), [
    external, cycle, { ...gurobi, name: "Gurobi MILP" },
  ]);
  assert.deepEqual(visibleRunStrategies([external, unavailable]), [external, unavailable]);
  assert.deepEqual(visibleRunStrategies([external]), [external]);
  assert.equal(runStrategyDisplayName("cycle", "GNN"), "Cycle");
  assert.equal(runStrategyDisplayName(gurobi.strategy), "Gurobi MILP");
  assert.equal(runStrategyDisplayName(external.strategy, external.name), "Solo25");
});

test("无草稿直接导航且不保存", async () => {
  assert.equal(await resolveTestDraft(false, () => assert.fail(), () => assert.fail(), () => assert.fail()), true);
});

test("取消离开保留草稿，不产生读写副作用", async () => {
  assert.equal(await resolveTestDraft(true, async () => "cancel", () => assert.fail(), () => assert.fail()), false);
});

test("保存成功后才允许导航", async () => {
  const calls = [];
  assert.equal(await resolveTestDraft(true, async () => "save", async () => { calls.push("saved"); }, () => assert.fail()), true);
  assert.deepEqual(calls, ["saved"]);
});

test("放弃仅还原已保存测试，不写回草稿", async () => {
  let restored = false;
  assert.equal(await resolveTestDraft(true, async () => "discard", () => assert.fail(), async () => { restored = true; }), true);
  assert.equal(restored, true);
});

test("保存失败阻断导航，不静默放弃草稿", async () => {
  await assert.rejects(resolveTestDraft(true, async () => "save", async () => { throw new Error("保存失败"); }, () => assert.fail()), /保存失败/);
});

test("慢速复制期间的重复触发只执行一次创建请求", async () => {
  const states = [];
  let release;
  let calls = 0;
  const blocked = new Promise(resolve => { release = resolve; });
  const coordinator = createTestCreationCoordinator(context => states.push(context));
  const context = { mode: "copy", sourceTestId: "test-1", sourceName: "原测试" };
  const operation = async () => { calls += 1; await blocked; return "copy-1"; };

  const first = coordinator.run(context, operation);
  const repeated = coordinator.run(context, operation);
  assert.equal(coordinator.isPending, true);
  assert.deepEqual(coordinator.pending, context);
  assert.equal(first, repeated);
  await Promise.resolve();
  assert.equal(calls, 1);
  release();
  assert.equal(await first, "copy-1");
  assert.equal(coordinator.isPending, false);
  assert.equal(coordinator.pending, null);
  assert.deepEqual(states, [context, null]);
});

test("创建失败后解除防重状态，允许用户重试", async () => {
  const coordinator = createTestCreationCoordinator();
  await assert.rejects(
    coordinator.run(
      { mode: "new", sourceTestId: "", sourceName: "" },
      async () => { throw new Error("模拟失败"); },
    ),
    /模拟失败/,
  );
  assert.equal(coordinator.isPending, false);
  assert.equal(await coordinator.run(
    { mode: "new", sourceTestId: "", sourceName: "" },
    async () => "retry-ok",
  ), "retry-ok");
});
