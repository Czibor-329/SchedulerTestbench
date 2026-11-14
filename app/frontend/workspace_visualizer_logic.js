var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, { get: all[name], enumerable: true });
};
var __copyProps = (to, from, except, desc) => {
  if (from && typeof from === "object" || typeof from === "function") {
    for (let key of __getOwnPropNames(from))
      if (!__hasOwnProp.call(to, key) && key !== except)
        __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
  }
  return to;
};
var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);

// src/workspace_visualizer_test_entry.ts
var workspace_visualizer_test_entry_exports = {};
__export(workspace_visualizer_test_entry_exports, {
  ReplayObjectInspectorController: () => ReplayObjectInspectorController,
  annotateReplayTopology: () => annotateReplayTopology,
  applyReplayObjectSelection: () => applyReplayObjectSelection,
  atmosphereRailMotion: () => atmosphereRailMotion,
  buildWorkspaceSnapshot: () => buildWorkspaceSnapshot,
  completedThroughputCount: () => completedThroughputCount,
  configuredRobotArms: () => configuredRobotArms,
  createVisualizationWorkspace: () => createVisualizationWorkspace,
  decisionAtTime: () => decisionAtTime,
  decisionBoundaryTimes: () => decisionBoundaryTimes,
  decisionSpaceSignature: () => decisionSpaceSignature,
  detectDeviceTopologyLayout: () => detectDeviceTopologyLayout,
  detectTerminalPlaybackDeadlock: () => detectTerminalPlaybackDeadlock,
  detectTopologyLayout: () => detectTopologyLayout,
  groupedBottleneckResources: () => groupedBottleneckResources,
  isAnalysisViewVisible: () => isAnalysisViewVisible,
  mountAnalysisWorkspace: () => mountAnalysisWorkspace,
  mountReplayInspectorDock: () => mountReplayInspectorDock,
  movelistResultSourceUrl: () => movelistResultSourceUrl,
  normalizeDecisionTrace: () => normalizeDecisionTrace,
  normalizeLoadPortReplenishments: () => normalizeLoadPortReplenishments,
  normalizeMovePayload: () => normalizeMovePayload,
  normalizeReplayLogPayload: () => normalizeReplayLogPayload,
  primitiveDecisionBoundaryTimes: () => primitiveDecisionBoundaryTimes,
  projectReplayObjectDetails: () => projectReplayObjectDetails,
  projectReplayWaferDestinations: () => projectReplayWaferDestinations,
  projectTopologyTransfers: () => projectTopologyTransfers,
  renderDecisionLens: () => renderDecisionLens,
  renderEquipmentTopology: () => renderEquipmentTopology,
  renderFrontSlotOverview: () => renderFrontSlotOverview,
  renderParallelRobotArms: () => renderParallelRobotArms,
  renderReplayObjectDetails: () => renderReplayObjectDetails,
  renderSchedulePerformance: () => renderSchedulePerformance,
  renderTestGroupAnalysis: () => renderTestGroupAnalysis,
  renderThroughputChart: () => renderThroughputChart,
  renderWaferDispatchProgress: () => renderWaferDispatchProgress,
  renderWaferResidenceChart: () => renderWaferResidenceChart,
  replayActionMatchesObject: () => replayActionMatchesObject,
  replayCommittedGenerations: () => replayCommittedGenerations,
  replayLogContext: () => replayLogContext,
  replayMaterialInstanceKey: () => replayMaterialInstanceKey,
  replayMoveMatchesObject: () => replayMoveMatchesObject,
  replayMoveMaterials: () => replayMoveMaterials,
  replayObjectEvents: () => replayObjectEvents,
  replayObjectIsCurrent: () => replayObjectIsCurrent,
  replayObjectKey: () => replayObjectKey,
  replayWaferWaitingSeconds: () => replayWaferWaitingSeconds,
  robotArmAnimation: () => robotArmAnimation,
  robotArmGeometry: () => robotArmGeometry,
  robotSlotWafers: () => robotSlotWafers,
  robotTransferReach: () => robotTransferReach,
  setReplayDockExpanded: () => setReplayDockExpanded,
  setReplayInspectorExpanded: () => setReplayInspectorExpanded,
  simplifyThroughputPoints: () => simplifyThroughputPoints,
  snapshotWithFullDeviceModules: () => snapshotWithFullDeviceModules,
  testGroupSummaryCsv: () => testGroupSummaryCsv,
  updateReplayThroughput: () => updateReplayThroughput,
  updateWaferProgressPanel: () => updateWaferProgressPanel,
  waferDispatchProgress: () => waferDispatchProgress
});
module.exports = __toCommonJS(workspace_visualizer_test_entry_exports);

// src/api_client.ts
async function requestJson(url, options = {}) {
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok || result?.ok === false) {
    throw new Error(result?.error || `\u670D\u52A1\u8FD4\u56DE ${response.status}`);
  }
  return result;
}
async function requestScheduleAnalysis(input, signal) {
  const result = await requestJson("/api/analysis/schedule", {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input)
  });
  return {
    analysis: result.analysis,
    bottleneck: result.bottleneck ?? null
  };
}
async function requestReplayDecision(input, signal) {
  const result = await requestJson("/api/analysis/replay-decision", {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input)
  });
  return result.decision;
}
async function requestDeadlockDiagnostic(input, signal) {
  const response = await fetch("/api/analysis/deadlock-diagnostic", {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input)
  });
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(result?.error || `\u670D\u52A1\u8FD4\u56DE ${response.status}`);
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const fallbackName = disposition.match(/filename="([^"]+)"/i)?.[1];
  return {
    blob: await response.blob(),
    fileName: encodedName ? decodeURIComponent(encodedName) : fallbackName || "deadlock-diagnostic.json"
  };
}

// src/wafer_dispatch_progress.ts
var PICK_TYPES = /* @__PURE__ */ new Set([0, 2]);
var SWAP_TYPE = 4;
var DUMMY_MATERIAL_ID_START = 1e5;
var timelineCache = /* @__PURE__ */ new WeakMap();
function values(value) {
  return Array.isArray(value) ? value : [];
}
function escape(value) {
  return String(value ?? "\u2014").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
}
function isPort(name, device) {
  const type = String(device?.Stations?.[name]?.Type ?? "").toLowerCase();
  return ["loadport", "dummyport"].includes(type) || /^(LP\d*|P\d+|.*PORT)$/i.test(name);
}
function instanceKey(move, wafer, index) {
  const tasks = values(move.TaskID);
  const jobs = values(move.PJobName);
  const batch = tasks[index] ?? tasks[0] ?? jobs[index] ?? jobs[0];
  return batch == null ? wafer : `${wafer}\0${batch}`;
}
function waferDispatchProgress(moves, time, device) {
  const cached = timelineCache.get(moves);
  if (cached && cached.device === device) {
    const progress = /* @__PURE__ */ new Map();
    for (const [key, events] of cached.steps) {
      let lower = 0;
      let upper = events.length;
      while (lower < upper) {
        const middle = Math.floor((lower + upper) / 2);
        if (events[middle].time <= time) lower = middle + 1;
        else upper = middle;
      }
      if (lower > 0) progress.set(key, events[lower - 1].step);
    }
    return { departures: cached.departures.filter((event) => event.time <= time), progress };
  }
  const stepEvents = /* @__PURE__ */ new Map();
  const processJobs = /* @__PURE__ */ new Map();
  const targets = /* @__PURE__ */ new Map();
  const departures = [];
  const cycles = /* @__PURE__ */ new Map();
  const completed = [...moves].sort((a, b) => Number(a.EndTime) - Number(b.EndTime) || Number(a.MoveID) - Number(b.MoveID));
  for (const move of completed) {
    const swap = Number(move.MoveType) === SWAP_TYPE;
    const groups = swap ? [["RecvMatList", "RecvMatStepIDList"], ["SendMatList", "SendMatStepIDList"]] : [["MatIDList", "StepIDList"]];
    for (const [groupIndex, [materials, steps]] of groups.entries()) values(move[materials]).forEach((id, index) => {
      const step = values(move[steps])[index];
      if (step !== void 0 && step !== null) {
        const key = instanceKey(move, String(id), index + (swap && groupIndex === 1 ? values(move.RecvMatList).length : 0));
        const events = stepEvents.get(key) ?? [];
        events.push({ time: Number(move.EndTime), step: String(step) });
        stepEvents.set(key, events);
        const jobIndex = index + (swap && groupIndex === 1 ? values(move.RecvMatList).length : 0);
        const job = values(move.PJobName)[jobIndex] ?? values(move.PJobName)[0];
        if (job != null) processJobs.set(key, String(job));
        const stepTargets = targets.get(key) ?? /* @__PURE__ */ new Map();
        if (move.CurState) stepTargets.set(String(step), String(move.CurState));
        targets.set(key, stepTargets);
      }
    });
    if (!PICK_TYPES.has(Number(move.MoveType)) && !swap) continue;
    values(move[swap ? "RecvMatList" : "MatIDList"]).forEach((id, index) => {
      const source = String(values(move[swap ? "StationList" : "SrcStationList"])[index] ?? "");
      if (!isPort(source, device)) return;
      const wafer = String(id);
      const key = instanceKey(move, wafer, index);
      const cycle = (cycles.get(key) ?? 0) + 1;
      cycles.set(key, cycle);
      departures.push({ wafer, key, source, cycle, time: Number(move.EndTime), moveId: Number(move.MoveID) });
    });
  }
  timelineCache.set(moves, { departures, steps: stepEvents, sequences: plannedSteps(moves), device, processJobs, targets });
  return waferDispatchProgress(moves, time, device);
}
function plannedSteps(moves) {
  const result = /* @__PURE__ */ new Map();
  for (const move of [...moves].sort((a, b) => Number(a.EndTime) - Number(b.EndTime) || Number(a.MoveID) - Number(b.MoveID))) {
    const groups = Number(move.MoveType) === SWAP_TYPE ? [["RecvMatList", "RecvMatStepIDList"], ["SendMatList", "SendMatStepIDList"]] : [["MatIDList", "StepIDList"]];
    groups.forEach(([materials, steps], groupIndex) => values(move[materials]).forEach((id, index) => {
      const step = values(move[steps])[index];
      if (step == null) return;
      const offset = groupIndex === 1 ? values(move.RecvMatList).length : 0;
      const key = instanceKey(move, String(id), index + offset);
      const sequence = result.get(key) ?? [];
      if (!sequence.includes(String(step))) sequence.push(String(step));
      result.set(key, sequence);
    }));
  }
  return result;
}
function renderWaferDispatchProgress(moves, snapshot, device, resolveRoute) {
  const { departures, progress } = waferDispatchProgress(moves, snapshot.time, device);
  const locations = /* @__PURE__ */ new Map();
  for (const item of [...snapshot.modules, ...snapshot.robots]) for (const wafer of item.wafers) locations.set(String(wafer), item.name);
  const latest = new Map(departures.map((event, index) => [event.wafer, index]));
  const active = departures.map((event, index) => ({ event, index })).filter(({ event, index }) => {
    return latest.get(event.wafer) === index;
  });
  if (!active.length) return '<p class="wafer-progress-note">\u5F53\u524D\u6CA1\u6709\u5DF2\u8FDB\u5165\u6D41\u7A0B\u7684\u6676\u5706\u3002</p>';
  const sequences = timelineCache.get(moves).sequences;
  const rows = active.map(({ event, index }) => {
    const dummy = /dummy/i.test(event.source) || Number(event.wafer) >= DUMMY_MATERIAL_ID_START;
    const step = progress.get(event.key);
    const sequence = sequences.get(event.key) ?? [];
    const current = sequence.indexOf(step ?? "");
    const label = dummy ? event.wafer : snapshot.waferOrigins[event.wafer] || event.wafer;
    const cached = timelineCache.get(moves);
    const route = resolveRoute?.(cached.processJobs.get(event.key) ?? "");
    const stages = values(route?.stages);
    const nodes = sequence.map((id, position) => {
      const stage = stages.find((stage2) => String(stage2.stepId) === id);
      const resources = stage ? values(stage.visits).map((visit) => String(visit.stationName ?? "")) : [cached.targets.get(event.key)?.get(id) ?? ""];
      const known = resources.filter(Boolean);
      const robot = known.length > 0 && known.every((name) => Boolean(device?.Robots?.[name]));
      const kind = known.length ? robot ? "robot" : "station" : "unknown";
      const description = `${kind === "robot" ? "RobotStep" : kind === "station" ? "StationStep" : "\u7C7B\u578B\u672A\u77E5"} \xB7 ${known.join("/") || "\u672A\u77E5\u6A21\u5757"} \xB7 ${position < current ? "\u5DF2\u8D8A\u8FC7" : position === current ? "\u5F53\u524D\u6B65\u9AA4" : "\u540E\u7EED\u6B65\u9AA4"}`;
      return `<li class="wafer-step step-${kind} ${position < current ? "is-past" : position === current ? "is-current" : "is-future"}" ${position === current ? 'aria-current="step"' : ""} title="${escape(description)}" aria-label="${escape(description)}"><span aria-hidden="true">${kind === "unknown" ? "?" : ""}</span></li>`;
    }).join("");
    return `<article class="wafer-progress-item${dummy ? " is-dummy" : ""}" aria-label="${escape(label)}\uFF0C\u53D1\u7247\u987A\u5E8F ${index + 1}\uFF0C\u5F53\u524D Step ${escape(step)}">
      <div class="wafer-progress-heading"><strong title="MatID ${escape(event.wafer)}">${escape(label)}</strong>${dummy ? '<small class="dummy-badge">DUMMY</small>' : ""}<span class="wafer-location" title="${escape(locations.get(event.wafer) ?? event.source)}">${escape(locations.get(event.wafer) ?? event.source)}</span></div>
      ${nodes ? `<ol class="wafer-step-track" aria-label="MoveList \u4E2D\u7684\u6B65\u9AA4\u987A\u5E8F">${nodes}</ol>` : '<p class="wafer-progress-note">\u6B65\u9AA4\u672A\u77E5</p>'}
    </article>`;
  }).join("");
  return `<div class="wafer-progress-scroll">${rows}</div>`;
}
function updateWaferProgressPanel(panel, html) {
  if (panel.dataset.progressMarkup === html) return;
  panel.innerHTML = html;
  panel.dataset.progressMarkup = html;
  const scroller = panel.querySelector(".wafer-progress-scroll");
  if (scroller) scroller.scrollTop = scroller.scrollHeight;
}

// src/replay_throughput.ts
var chartSources = /* @__PURE__ */ new WeakMap();
function completedThroughputCount(points, time) {
  let left = 0;
  let right = points.length;
  while (left < right) {
    const middle = Math.floor((left + right) / 2);
    if (points[middle].completedAt <= time) left = middle + 1;
    else right = middle;
  }
  return left;
}
function updateReplayThroughput(root, time, redraw) {
  const panel = root.getElementById("visualPerformance");
  if (!panel) return;
  const range = panel.querySelector("#throughputRangeSelect")?.value ?? "wafer:30";
  const mode = panel.querySelector("#throughputMetricSelect")?.value ?? "rolling";
  const windowSize = panel.querySelector("#throughputWindowSize")?.value ?? "5";
  const activeKey = mode === "rolling" ? `rolling-${windowSize}` : "cumulative";
  let currentValue;
  panel.querySelectorAll("[data-throughput-points]").forEach((chart) => {
    let source = chartSources.get(chart);
    if (!source) {
      source = { points: JSON.parse(chart.dataset.throughputPoints), key: "" };
      chartSources.set(chart, source);
    }
    const count = completedThroughputCount(source.points, time);
    const latest = count ? source.points[count - 1] : void 0;
    if (chart.dataset.throughputChart === activeKey) currentValue = latest?.throughputPerHour;
    const canvas = chart.querySelector(".throughput-chart-canvas");
    const key = `${count}:${range}:${canvas?.clientWidth ?? 0}`;
    if (source.key === key) return;
    source.key = key;
    const points = source.points.slice(0, count);
    chart.dataset.throughputPoints = JSON.stringify(points);
    if (points.length) redraw(chart, range);
    else if (canvas) canvas.innerHTML = '<div class="analysis-empty-state">\u5F53\u524D\u65F6\u523B\u6837\u672C\u4E0D\u8DB3</div>';
    const summary = panel.querySelector(`[data-throughput-summary="${chart.dataset.throughputChart}"]`);
    if (summary) {
      const average = points.length ? points.reduce((sum, point) => sum + point.throughputPerHour, 0) / points.length : 0;
      summary.innerHTML = latest ? `<span><small>\u622A\u81F3\u5F53\u524D</small><b>${latest.throughputPerHour.toFixed(1)}</b><em>\u7247/h</em></span><span><small>\u5E73\u5747</small><b>${average.toFixed(1)}</b><em>\u7247/h</em></span>` : "<span><small>\u622A\u81F3\u5F53\u524D</small><b>\u2014</b><em>\u6837\u672C\u4E0D\u8DB3</em></span>";
    }
  });
  const value = root.querySelector("#visualReplayKpis .is-primary .performance-kpi-value");
  if (value) {
    const content = `<strong>${currentValue === void 0 ? "\u2014" : currentValue.toFixed(1)}</strong>${currentValue === void 0 ? "" : "<small>\u7247/h</small>"}`;
    if (value.innerHTML !== content) value.innerHTML = content;
  }
}

// src/analysis_workspace.ts
var WINDOW_TITLES = { throughput: "\u4EA7\u80FD\u5206\u6790", bottleneck: "\u74F6\u9888\u5206\u6790", residence: "\u9A7B\u7559\u65F6\u95F4\u5206\u6790" };
var controllers = /* @__PURE__ */ new WeakMap();
function renderAnalysisPlaceholder(content) {
  return Object.keys(WINDOW_TITLES).map(
    (name) => `<section class="analysis-window" data-analysis-window="${name}">${content}</section>`
  ).join("");
}
function isAnalysisViewVisible(name, selected) {
  return name === "throughput" || name === selected;
}
function mountAnalysisWorkspace(panel, redrawThroughput, options = {}) {
  if (!panel.querySelector("[data-analysis-window]")) return;
  let controller = controllers.get(panel);
  if (!controller) {
    controller = new AnalysisWorkspaceController(panel, redrawThroughput);
    controllers.set(panel, controller);
  }
  controller.onExpand = options.onExpand;
  controller.mount(options.resetExpanded);
}
function closeAnalysisWorkspace(panel) {
  controllers.get(panel)?.close();
}
var AnalysisWorkspaceController = class {
  /** 委托标签点击和方向键导航；尺寸观察仅重绘现有曲线。 */
  constructor(panel, redrawThroughput) {
    this.panel = panel;
    panel.ownerDocument.defaultView?.addEventListener("resize", () => this.updateExpandedLayout());
    panel.ownerDocument.defaultView?.addEventListener("scroll", () => this.updateExpandedLayout(), true);
    this.resizeObserver = new ResizeObserver(() => {
      const range = panel.querySelector("#throughputRangeSelect")?.value ?? "wafer:30";
      panel.querySelectorAll("[data-throughput-points]").forEach((chart) => {
        if (!chart.hidden) redrawThroughput(chart, range);
      });
      this.updateExpandedLayout();
    });
    panel.addEventListener("click", (event) => {
      const toggle = event.target.closest("[data-analysis-toggle]");
      if (toggle) {
        this.expanded = !this.expanded;
        this.select(this.selected, false);
        toggle.focus({ preventScroll: true });
        if (this.expanded) this.onExpand?.();
        return;
      }
      const tab = event.target.closest("[data-analysis-tab]");
      if (!tab) return;
      this.select(tab.dataset.analysisTab, true);
    });
    panel.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        const window2 = event.target.closest("[data-analysis-window]");
        if (window2?.dataset.expanded === "true") {
          this.expanded = false;
          this.select(this.selected, false);
          this.panel.querySelector(`[data-analysis-window="${this.selected}"] [data-analysis-toggle]`)?.focus();
          event.preventDefault();
        }
        return;
      }
      if (!event.target.matches?.("[data-analysis-tab]")) return;
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === "Home" ? "bottleneck" : event.key === "End" ? "residence" : this.selected === "bottleneck" ? "residence" : "bottleneck";
      this.select(next, true);
    });
  }
  panel;
  onExpand;
  selected = "bottleneck";
  expanded = false;
  topLayer = 1e3;
  resizeObserver;
  /** 退出回放后释放当前窗口的布局观察和加载回调。 */
  close() {
    this.resizeObserver.disconnect();
    this.expanded = false;
    this.onExpand = void 0;
  }
  /** 创建紧凑标题栏，保留筛选控件节点及其事件，右侧标签与控件同栏。 */
  mount(resetExpanded = false) {
    if (resetExpanded) this.expanded = false;
    this.resizeObserver.disconnect();
    this.panel.classList.add("analysis-fixed-workspace");
    this.panel.querySelectorAll("[data-analysis-window]").forEach((window2) => {
      const name = window2.dataset.analysisWindow;
      if (window2.querySelector(".analysis-window-titlebar")) {
        this.resizeObserver.observe(window2);
        return;
      }
      const body = this.panel.ownerDocument.createElement("div");
      body.className = "analysis-window-body";
      while (window2.firstChild) body.append(window2.firstChild);
      window2.append(body);
      const tabs = name === "throughput" ? `<h3>${WINDOW_TITLES[name]}</h3>` : `<div class="analysis-view-tabs" role="tablist" aria-label="\u53F3\u4FA7\u5206\u6790\u89C6\u56FE">${["bottleneck", "residence"].map((view) => `<button type="button" role="tab" id="analysis-tab-${name}-${view}" data-analysis-tab="${view}" aria-controls="analysis-view-${view}">${WINDOW_TITLES[view]}</button>`).join("")}</div>`;
      window2.insertAdjacentHTML("afterbegin", `<header class="analysis-window-titlebar">${tabs}</header>`);
      const titlebar = window2.querySelector(".analysis-window-titlebar");
      const controls = body.querySelector(".analysis-section-head");
      if (controls) {
        Array.from(controls.children).forEach((control) => {
          if (!control.classList.contains("analysis-section-title")) titlebar.append(control);
        });
        controls.remove();
      }
      window2.id = `analysis-view-${name}`;
      body.id = `analysis-body-${name}`;
      if (name !== "throughput") titlebar.insertAdjacentHTML("beforeend", `<button type="button" class="analysis-window-toggle" data-analysis-toggle aria-controls="analysis-body-throughput analysis-body-bottleneck analysis-body-residence">\u5C55\u5F00\u5168\u90E8</button>`);
      window2.setAttribute("role", name === "throughput" ? "region" : "tabpanel");
      if (name === "throughput") window2.setAttribute("aria-label", WINDOW_TITLES[name]);
      else window2.setAttribute("aria-labelledby", `analysis-tab-${name}-${name}`);
      this.resizeObserver.observe(window2);
    });
    this.select(this.selected, false);
    this.resizeObserver.observe(this.panel);
    if (this.expanded) this.onExpand?.();
  }
  /** 切换右侧可见视图并同步可访问状态；可选将焦点移到新视图的当前标签。 */
  select(selected, focus) {
    this.selected = selected;
    this.panel.querySelectorAll("[data-analysis-window]").forEach((window2) => {
      const name = window2.dataset.analysisWindow;
      window2.hidden = !isAnalysisViewVisible(window2.dataset.analysisWindow, selected);
      const expanded = this.expanded;
      window2.dataset.expanded = String(expanded);
      window2.querySelector(".analysis-window-body").hidden = !expanded;
      this.panel.querySelectorAll("[data-analysis-toggle]").forEach((toggle) => {
        toggle.textContent = expanded ? "\u6700\u5C0F\u5316" : "\u5C55\u5F00\u5168\u90E8";
        toggle.setAttribute("aria-expanded", String(expanded));
      });
      if (expanded && !window2.hidden) {
        window2.style.zIndex = String(++this.topLayer);
      } else window2.removeAttribute("style");
      window2.querySelectorAll("[data-analysis-tab]").forEach((tab) => {
        const active = tab.dataset.analysisTab === selected;
        tab.setAttribute("aria-selected", String(active));
        tab.tabIndex = active ? 0 : -1;
      });
    });
    this.updateExpandedLayout();
    if (focus) this.panel.querySelector(`[data-analysis-window="${selected}"] [data-analysis-tab="${selected}"]`)?.focus({ preventScroll: true });
  }
  /** 依据可见工作区更新展开窗口位置和高度；隐藏时保留有效位置，重新显示后重新测量。 */
  updateExpandedLayout() {
    if (!this.expanded || !this.panel.getClientRects().length) return;
    const bounds = this.panel.getBoundingClientRect();
    if (bounds.width <= 0) return;
    const narrow = this.panel.ownerDocument.defaultView.innerWidth <= 1100;
    this.panel.querySelectorAll("[data-analysis-window]").forEach((window2) => {
      if (window2.hidden) return;
      const name = window2.dataset.analysisWindow;
      const width = narrow ? bounds.width : bounds.width * (name === "throughput" ? 1.15 / 2.15 : 1 / 2.15);
      window2.style.setProperty("--analysis-overlay-left", `${name === "throughput" || narrow ? bounds.left : bounds.right - width}px`);
      window2.style.setProperty("--analysis-overlay-width", `${width}px`);
    });
    this.updateExpandedHeight();
  }
  /** 用右侧实际内容末端确定两窗共享高度，避免正文伸展产生的空白计入高度。 */
  updateExpandedHeight() {
    if (!this.expanded) return;
    const window2 = this.panel.querySelector(`[data-analysis-window="${this.selected}"]`);
    if (!window2 || window2.hidden) return;
    const body = window2.querySelector(".analysis-window-body");
    const header = window2.querySelector(".analysis-window-titlebar");
    const contentBottom = Math.max(body.getBoundingClientRect().top, ...Array.from(body.children).filter((child) => child.getClientRects().length > 0).map((child) => child.getBoundingClientRect().bottom));
    const windowBorderHeight = 2;
    const height = Math.ceil(header.getBoundingClientRect().height + contentBottom - body.getBoundingClientRect().top + body.scrollTop + windowBorderHeight);
    this.panel.style.setProperty("--analysis-overlay-height", `${height}px`);
  }
};

// src/replay_inspector_dock.ts
var mountedDocks = /* @__PURE__ */ new WeakSet();
function setReplayInspectorExpanded(dock, expanded) {
  dock.querySelectorAll("[data-replay-dock-window]").forEach((window2) => setReplayDockExpanded(window2, expanded));
}
function observeAnalysisBoundary(dock) {
  const workspace = dock.closest(".topology-playback");
  const panel = workspace?.querySelector(".replay-analysis-panel");
  if (!workspace || !panel) return;
  let pending = false;
  const update = () => {
    if (pending || workspace.hidden) return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      const bounds = workspace.getBoundingClientRect();
      if (!bounds.height) return;
      const expanded = panel.querySelector('.analysis-window[data-expanded="true"]:not([hidden])');
      const boundary = (expanded || panel).getBoundingClientRect().top;
      dock.style.bottom = `${Math.max(0, bounds.bottom - boundary)}px`;
    });
  };
  new MutationObserver(update).observe(panel, { subtree: true, childList: true, attributes: true });
  const resizeObserver = new ResizeObserver(update);
  resizeObserver.observe(workspace);
  resizeObserver.observe(panel);
  window.addEventListener("resize", update);
  update();
}
function setReplayDockExpanded(window2, expanded) {
  const body = window2.querySelector(".replay-dock-window-body");
  const toggle = window2.querySelector("[data-replay-dock-toggle]");
  if (!body || !toggle) return;
  window2.dataset.expanded = String(expanded);
  body.hidden = !expanded;
  const title = window2.querySelector("h3")?.textContent || "\u5C55\u5F00";
  toggle.textContent = expanded ? "\u6700\u5C0F\u5316" : title;
  toggle.setAttribute("aria-expanded", String(expanded));
}
function mountReplayInspectorDock(dock) {
  dock.querySelectorAll("[data-replay-dock-window]").forEach((window2) => setReplayDockExpanded(window2, false));
  if (mountedDocks.has(dock)) return;
  mountedDocks.add(dock);
  observeAnalysisBoundary(dock);
  dock.addEventListener("click", (event) => {
    const toggle = event.target.closest("[data-replay-dock-toggle]");
    const window2 = toggle?.closest("[data-replay-dock-window]");
    if (!toggle || !window2) return;
    setReplayInspectorExpanded(dock, window2.dataset.expanded !== "true");
    toggle.focus({ preventScroll: true });
  });
  dock.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    const window2 = event.target.closest("[data-replay-dock-window]");
    if (!window2 || window2.dataset.expanded !== "true") return;
    setReplayInspectorExpanded(dock, false);
    window2.querySelector("[data-replay-dock-toggle]")?.focus({ preventScroll: true });
    event.preventDefault();
  });
}

// src/topology_robot_mechanism.ts
var REST_REACH = 58;
var ATR_RETRACTED_REACH = 42;
var CLAW_SCALE = 0.8;
var ARM_SEPARATION = 44;
var CLAW_SEPARATION = 18;
var SHOULDER_SEPARATION = 16;
var EXTENDED_ELBOW_RATIO = 0.12;
var CLAW_STEM_OFFSET = 23;
var CLAW_PATH = "M -23 -4 L -15 -4 Q -8 -4 -7 -14 L 14 -20 L 16 -18 L -1 -12 Q -8 0 -1 12 L 16 18 L 14 20 L -7 14 Q -8 4 -15 4 L -23 4 Z";
var HANDOFF_PROGRESS = 0.5;
var SWAP_MOVE = 4;
function values2(value) {
  return Array.isArray(value) ? value : [];
}
function configuredRobotArms(definition) {
  const arms = Object.entries(definition.ArmInfo ?? {}).filter(([, arm]) => arm && typeof arm === "object").map(([name, arm]) => ({
    name,
    enabled: arm.IsEnable !== false,
    slots: [...new Set(values2(arm.SlotIDs).map(Number).filter((slot) => Number.isInteger(slot) && slot > 0))]
  }));
  if (arms.length) return arms;
  const declaredSlots = values2(definition.Slots).map(Number).filter((slot) => Number.isInteger(slot) && slot > 0);
  const slots = declaredSlots.length ? declaredSlots : Array.from({ length: Math.max(1, Math.floor(Number(definition.Capacity) || 1)) }, (_, index) => index + 1);
  return slots.map((slot) => ({ name: `Arm${slot}`, enabled: true, slots: [slot] }));
}
function transferStages(move) {
  const type = Number(move.MoveType);
  const stage = (kind, slots, materials, stations, stationSlots) => values2(move[materials]).map((wafer, index) => ({
    kind,
    wafer: String(wafer),
    robotSlot: Number(values2(move[slots])[index] ?? 0),
    station: String(values2(move[stations])[index] ?? values2(move[stations])[0] ?? ""),
    stationSlot: Number(values2(move[stationSlots])[index] ?? 0)
  }));
  if (type === SWAP_MOVE) {
    const pick = stage("pick", "RecvSlotList", "RecvMatList", "StationList", "StnSendSlotList");
    const place = stage("place", "SendSlotList", "SendMatList", "StationList", "StnRecvSlotList");
    return Number(move.SwapMode) === 1 ? [place, pick] : [pick, place];
  }
  if (type === 0 || type === 2) return [stage("pick", "RobotSlotList", "MatIDList", "SrcStationList", "SrcSlotList")];
  if (type === 1 || type === 3) return [stage("place", "RobotSlotList", "MatIDList", "DestStationList", "DestSlotList")];
  return [];
}
function robotSlotWafers(moves, time, name, heldWafers) {
  const byWafer = /* @__PURE__ */ new Map();
  const relevant = moves.filter((move) => move.ModuleName === name);
  for (const move of relevant) {
    for (const transfer of transferStages(move).flat()) {
      if (transfer.robotSlot > 0 && !byWafer.has(transfer.wafer)) byWafer.set(transfer.wafer, transfer.robotSlot);
    }
  }
  for (const move of [...relevant].sort((a, b) => Number(a.EndTime) - Number(b.EndTime))) {
    if (Number(move.EndTime) > time) continue;
    for (const transfer of transferStages(move).flat()) {
      if (transfer.kind === "pick" && transfer.robotSlot > 0) byWafer.set(transfer.wafer, transfer.robotSlot);
    }
  }
  return Object.fromEntries(heldWafers.filter((wafer) => byWafer.has(wafer)).map((wafer) => [byWafer.get(wafer), wafer]));
}
function robotArmAnimation(definitions, slotWafers, move, time) {
  const arms = definitions.map((arm) => ({
    ...arm,
    progress: null,
    target: "",
    wafers: Object.fromEntries(arm.slots.map((slot) => [slot, slotWafers[slot] ?? ""]))
  }));
  const transfers = [];
  if (!move) return { arms, transfers };
  const stages = transferStages(move);
  const duration = Number(move.EndTime) - Number(move.StartTime);
  const progress = duration > 0 ? Math.max(0, Math.min(1, (time - Number(move.StartTime)) / duration)) : 1;
  stages.forEach((stage, index) => {
    const localProgress = progress * stages.length - index;
    for (const transfer of stage) {
      const enabledSlots = arms.filter((arm2) => arm2.enabled).flatMap((arm2) => arm2.slots);
      const slot = transfer.robotSlot || (enabledSlots.length === 1 ? enabledSlots[0] : 0);
      const arm = arms.find((arm2) => arm2.enabled && arm2.slots.includes(slot));
      if (!arm) continue;
      if (localProgress >= 0 && localProgress < 1) {
        arm.progress = localProgress;
        arm.target = transfer.station;
      }
      if (localProgress >= HANDOFF_PROGRESS) {
        arm.wafers[slot] = transfer.kind === "pick" ? transfer.wafer : "";
        transfers.push({ ...transfer, robotSlot: slot });
      }
    }
  });
  return { arms, transfers };
}
function robotTransferReach(distance, progress, restReach = REST_REACH) {
  return restReach + (distance - restReach) * extensionFraction(progress);
}
function extensionFraction(progress) {
  if (progress === null) return 0;
  const bounded = Math.max(0, Math.min(1, progress));
  const phase = Math.min(1, bounded * 3, (1 - bounded) * 3);
  return phase * phase * (3 - 2 * phase);
}
function robotArmGeometry(reach, index, count, progress, targetSeparation = 0) {
  const side = index < (count - 1) / 2 ? -1 : 1;
  const shoulder = (index - (count - 1) / 2) * SHOULDER_SEPARATION;
  const fraction = extensionFraction(progress);
  const tipY = (index - (count - 1) / 2) * (ARM_SEPARATION * (1 - fraction) + targetSeparation * fraction);
  const bend = (1 - fraction) / 2 + fraction * EXTENDED_ELBOW_RATIO;
  return {
    shoulder,
    tipY,
    elbowX: reach / 2 - side * (tipY - shoulder) * bend,
    elbowY: (shoulder + tipY) / 2 + side * reach * bend
  };
}
function renderParallelRobotArms(arms, distance, renderWafer, escape3, targetGeometry, occlusions = [], maskPrefix = "robot", mechanism = "articulated", stackedArms = false) {
  const waferLayers = [];
  const moving = arms.some((arm) => extensionFraction(arm.progress) > 0);
  const markup = arms.map((arm, index) => {
    const geometry = arm.target ? targetGeometry?.(arm.target) : void 0;
    const visibleProgress = targetGeometry && arm.target && !geometry ? null : arm.progress;
    const reach = robotTransferReach(
      geometry?.distance ?? distance,
      visibleProgress,
      mechanism === "telescopic" ? ATR_RETRACTED_REACH : REST_REACH
    );
    const { shoulder, elbowX, elbowY, tipY } = robotArmGeometry(reach, stackedArms ? 0 : index, stackedArms ? 1 : arms.length, visibleProgress);
    const verticalSlots = mechanism === "telescopic";
    const visibleSlots = verticalSlots ? arm.slots.slice(0, 1) : arm.slots;
    const faded = stackedArms && moving && !extensionFraction(visibleProgress);
    const hidden = stackedArms && !moving && index > 0;
    const clawSpacing = CLAW_SEPARATION;
    const branches = stackedArms ? visibleSlots.map((slot, slotIndex) => {
      const branchIndex = (geometry?.slotSpacing ?? 0) < 0 ? visibleSlots.length - 1 - slotIndex : slotIndex;
      const shape = robotArmGeometry(
        reach,
        branchIndex,
        visibleSlots.length,
        visibleProgress,
        Math.abs(geometry?.slotSpacing ?? ARM_SEPARATION)
      );
      const angle = Math.atan2(shape.tipY - shape.elbowY, reach - shape.elbowX);
      const mountX2 = reach - CLAW_STEM_OFFSET * CLAW_SCALE * Math.cos(angle);
      const mountY2 = shape.tipY - CLAW_STEM_OFFSET * CLAW_SCALE * Math.sin(angle);
      return { ...shape, slot, angle, path: `M 0 ${shape.shoulder} L ${shape.elbowX} ${shape.elbowY} L ${mountX2} ${mountY2}` };
    }) : [];
    const clawAngle = mechanism === "telescopic" || stackedArms ? 0 : Math.atan2(tipY - elbowY, reach - elbowX);
    const mountX = reach - CLAW_STEM_OFFSET * CLAW_SCALE * Math.cos(clawAngle);
    const mountY = tipY - CLAW_STEM_OFFSET * CLAW_SCALE * Math.sin(clawAngle);
    const linkPath = stackedArms ? branches.map((branch) => branch.path).join(" ") : mechanism === "telescopic" ? `M 0 ${tipY} L ${mountX} ${mountY}` : `M 0 ${shoulder} L ${elbowX} ${elbowY} L ${mountX} ${mountY}`;
    const wristHalfWidth = (visibleSlots.length - 1) * clawSpacing / 2;
    const wristPath = !stackedArms && visibleSlots.length > 1 ? ` M ${mountX} ${mountY - wristHalfWidth} V ${mountY + wristHalfWidth}` : "";
    const claws = visibleSlots.map((slot, slotIndex) => {
      const branch = branches[slotIndex];
      const y = branch?.tipY ?? tipY + (slotIndex - (visibleSlots.length - 1) / 2) * clawSpacing;
      return `<g class="parallel-robot-claw" data-robot-slot="${slot}" transform="translate(${reach} ${y}) rotate(${(branch?.angle ?? clawAngle) * 180 / Math.PI}) scale(${CLAW_SCALE})">
        <path d="${CLAW_PATH}"/>
      </g>`;
    }).join("");
    const waferSlots = verticalSlots ? arm.slots.filter((slot) => arm.wafers[slot]).slice(0, 1) : arm.slots;
    const wafers = waferSlots.map((slot, slotIndex) => {
      if (stackedArms && !moving && arms.slice(0, index).some((upper) => upper.wafers[upper.slots[slotIndex]])) return "";
      const wafer = arm.wafers[slot];
      const y = branches[slotIndex]?.tipY ?? tipY + (slotIndex - (waferSlots.length - 1) / 2) * clawSpacing;
      return wafer ? `<span class="parallel-robot-wafers" data-held-slot="${slot}" style="left:${reach}px;top:${y}px">${renderWafer(wafer)}</span>` : "";
    }).join("");
    const localAngle = geometry?.angle ?? 0;
    waferLayers.push(`<div class="parallel-robot-wafer-layer" style="--robot-arm-local-angle:${localAngle}deg;opacity:${faded ? 0.3 : 1}">${wafers}</div>`);
    const maskId = `robot-mask-${Array.from(maskPrefix).map((character) => character.codePointAt(0)).join("-")}-${index}`;
    const radians = localAngle * Math.PI / 180;
    const holes = occlusions.map((point) => `<circle cx="${point.x * Math.cos(radians) + point.y * Math.sin(radians)}" cy="${-point.x * Math.sin(radians) + point.y * Math.cos(radians)}" r="${point.radius}" fill="black"/>`).join("");
    return `<div class="parallel-robot-arm${arm.progress === null ? "" : " is-transferring"}${arm.enabled ? "" : " is-disabled"}" data-arm="${escape3(arm.name)}" style="--robot-reach:${reach.toFixed(2)}px;--robot-arm-local-angle:${localAngle}deg;${hidden ? "visibility:hidden;" : faded ? "opacity:.3;" : ""}">
      <svg class="parallel-robot-arms" overflow="visible" aria-hidden="true">
        <defs><mask id="${maskId}" maskUnits="userSpaceOnUse" x="-2000" y="-2000" width="4000" height="4000"><rect x="-2000" y="-2000" width="4000" height="4000" fill="white"/>${holes}</mask></defs>
        <g mask="url(#${maskId})"><path class="parallel-robot-link" d="${linkPath}${wristPath}"/>
        <path class="parallel-robot-link-inset" d="${linkPath}${wristPath}"/>
        ${mechanism === "telescopic" ? `<path class="parallel-robot-slide" d="M 0 ${tipY} H ${reach / 2}"/>` : stackedArms ? branches.map((branch) => `<circle class="parallel-robot-joint" cx="${branch.elbowX}" cy="${branch.elbowY}" r="4"/>`).join("") : `<circle class="parallel-robot-joint" cx="${elbowX}" cy="${elbowY}" r="4"/>`}${claws}</g>
      </svg></div>`;
  }).join("");
  return `<div class="parallel-robot-mechanism">${markup}${waferLayers.join("")}</div>`;
}

// src/topology_transfer_projection.ts
function projectTopologyTransfers(snapshot, device) {
  const modules = snapshot.modules.map((module2) => ({
    ...module2,
    wafers: [...module2.wafers],
    processedWafers: [...module2.processedWafers],
    loadPortSlots: module2.loadPortSlots.map((slot) => ({ ...slot })),
    loadLockSlots: module2.loadLockSlots.map((slot) => ({ ...slot })),
    processSlots: module2.processSlots?.map((slot) => ({ ...slot }))
  }));
  const animations = /* @__PURE__ */ new Map();
  for (const robot of snapshot.robots) {
    const definition = device?.Robots?.[robot.name];
    const arms = definition ? configuredRobotArms(definition) : robot.arms ?? configuredRobotArms({ Capacity: robot.capacity });
    const slots = arms.flatMap((arm) => arm.slots);
    const slotWafers = { ...robot.slotWafers };
    if (slots.length === 1 && robot.wafers.length === 1 && !Object.keys(slotWafers).length) {
      slotWafers[slots[0]] = robot.wafers[0];
    }
    const move = snapshot.activeMoves.find((move2) => move2.ModuleName === robot.name);
    const preparation = robot.environment === "atmosphere" ? robot.railMotion?.preparationFraction ?? 0 : 0;
    const alignedMove = move && preparation ? {
      ...move,
      StartTime: Number(move.StartTime) + (Number(move.EndTime) - Number(move.StartTime)) * preparation
    } : move;
    const animation = robotArmAnimation(
      arms,
      slotWafers,
      alignedMove && snapshot.time < Number(alignedMove.StartTime) ? void 0 : alignedMove,
      snapshot.time
    );
    animations.set(robot.name, animation.arms);
    for (const transfer of animation.transfers) {
      const module2 = modules.find((module3) => module3.name === transfer.station);
      if (!module2) continue;
      const processed = robot.processedWafers.includes(transfer.wafer);
      if (transfer.kind === "pick") {
        module2.wafers = module2.wafers.filter((wafer) => wafer !== transfer.wafer);
      } else if (!module2.wafers.includes(transfer.wafer)) {
        module2.wafers.push(transfer.wafer);
        if (processed) module2.processedWafers.push(transfer.wafer);
      }
      for (const slot of [...module2.loadPortSlots, ...module2.loadLockSlots, ...module2.processSlots ?? []]) {
        if (transfer.kind === "pick" && slot.wafer === transfer.wafer) {
          slot.wafer = "";
          slot.processed = false;
        } else if (transfer.kind === "place" && slot.slot === transfer.stationSlot) {
          slot.wafer = transfer.wafer;
          slot.processed = processed;
        }
      }
    }
  }
  return { modules, animations };
}

// src/topology_loadlock_doors.ts
var PREPARE = 6;
var COMPLETE = 7;
var TRANSFERS = /* @__PURE__ */ new Set([0, 1, 2, 3, 4]);
var TIME_TOLERANCE = 1e-6;
var RELATED_ATMOSPHERE = 0;
var RELATED_VACUUM = 1;
function values3(value) {
  return value == null ? [] : Array.isArray(value) ? value : [value];
}
function robotKind(name, device) {
  const type = String(device?.Robots?.[name]?.Type ?? "");
  if (/HighVTM/i.test(type) || /VTR[_-]?2/i.test(name)) return "upper";
  if (/ATM/i.test(type) || /ATR|ATM/i.test(name)) return "atmosphere";
  if (/VTM|VAC/i.test(type) || /VTR|VAC/i.test(name)) return "vacuum";
  return void 0;
}
function indexTransfers(moves) {
  const index = { byId: /* @__PURE__ */ new Map(), dependents: /* @__PURE__ */ new Map(), starts: /* @__PURE__ */ new Map(), ends: /* @__PURE__ */ new Map() };
  const append = (map, key, move) => {
    const entries = map.get(key) ?? [];
    entries.push(move);
    map.set(key, entries);
  };
  for (const move of moves) {
    if (!TRANSFERS.has(Number(move.MoveType))) continue;
    if (move.MoveID !== void 0) index.byId.set(move.MoveID, move);
    for (const id of values3(move.PreMoveID)) append(index.dependents, Number(id), move);
    const stations = new Set([...values3(move.SrcStationList), ...values3(move.DestStationList), ...values3(move.StationList)].map(String));
    for (const station2 of stations) {
      append(index.starts, `${station2}:${Math.round(Number(move.StartTime) / TIME_TOLERANCE)}`, move);
      append(index.ends, `${station2}:${Math.round(Number(move.EndTime) / TIME_TOLERANCE)}`, move);
    }
  }
  return index;
}
function relatedRobot(door, index) {
  const explicit = String(door.Robot ?? "");
  if (explicit) return explicit;
  const closing = door.MoveType === COMPLETE;
  const boundary = Number(closing ? door.StartTime : door.EndTime);
  const bucket = Math.round(boundary / TIME_TOLERANCE);
  const dependencies = closing ? values3(door.PreMoveID).map((id) => index.byId.get(Number(id))).filter((move) => Boolean(move)) : index.dependents.get(Number(door.MoveID)) ?? [];
  const adjacent = [-1, 0, 1].flatMap((offset) => (closing ? index.ends : index.starts).get(`${door.ModuleName}:${bucket + offset}`) ?? []);
  const matches = (move) => {
    const stations = [...values3(move.SrcStationList), ...values3(move.DestStationList), ...values3(move.StationList)];
    if (!stations.map(String).includes(String(door.ModuleName))) return false;
    const materials = values3(door.MatIDList).map(String);
    const transported = values3(move.MatIDList).map(String);
    return !materials.length || !transported.length || materials.some((material) => transported.includes(material));
  };
  const related = dependencies.filter(matches);
  const selected = related.length ? related : adjacent.filter((move) => matches(move) && Math.abs(Number(closing ? move.EndTime : move.StartTime) - boundary) <= TIME_TOLERANCE);
  const robots = [...new Set(selected.map((move) => String(move.Robot || move.ModuleName || "")).filter(Boolean))];
  return robots.length === 1 ? robots[0] : void 0;
}
function projectLoadLockDoors(moves, device, time, names) {
  const result = /* @__PURE__ */ new Map();
  const transfers = indexTransfers(moves);
  for (const name of names) {
    const station2 = device?.Stations?.[name];
    const preparations = values3(station2?.PrePrepareTime);
    const linkedNames = preparations.flatMap((item) => [String(item.LastItem ?? ""), String(item.CurrentItem ?? "")]);
    const bridge = linkedNames.some((robot) => robotKind(robot, device) === "upper") || /^(UBR|DBR)$/i.test(name);
    const doors = { top: "closed", bottom: "closed", topLabel: bridge ? "\u4E0A\u7EA7\u771F\u7A7A\u4FA7" : "\u771F\u7A7A\u4FA7", bottomLabel: bridge ? "\u4E0B\u7EA7\u771F\u7A7A\u4FA7" : "\u5927\u6C14\u4FA7" };
    const sideForRobot = (robot) => {
      const kind = robotKind(robot, device);
      if (bridge) return kind === "upper" ? "top" : kind === "vacuum" ? "bottom" : void 0;
      return kind === "atmosphere" ? "bottom" : kind === "vacuum" || kind === "upper" ? "top" : void 0;
    };
    let previousSide;
    let environmentRobot = String(station2?.LastItem ?? "");
    for (const move of moves) {
      if (move.ModuleName !== name || Number(move.StartTime) > time) continue;
      if (move.MoveType === 10 && Number(move.EndTime) <= time) environmentRobot = String(move.CurState ?? "");
      if (move.MoveType !== PREPARE && move.MoveType !== COMPLETE) continue;
      const robot = relatedRobot(move, transfers);
      let side = robot ? sideForRobot(robot) : void 0;
      if (!side && move.MoveType === COMPLETE) side = previousSide;
      if (!side && !bridge) side = move.RelatedRobotType === RELATED_ATMOSPHERE ? "bottom" : move.RelatedRobotType === RELATED_VACUUM ? "top" : void 0;
      if (!side) side = sideForRobot(environmentRobot);
      const completed = Number(move.EndTime) <= time;
      if (side) {
        doors[side] = move.MoveType === PREPARE ? completed ? "open" : "opening" : completed ? "closed" : "closing";
        previousSide = side;
      } else {
        doors.top = doors.bottom = move.MoveType === COMPLETE && completed ? "closed" : "unknown";
      }
    }
    result.set(name, doors);
  }
  return result;
}

// src/topology_atmosphere_rail.ts
var PRE_TRANS_MOVE = 5;
var RAIL_PREPARATION_FRACTION = 0.25;
function station(move, field) {
  return Array.isArray(move[field]) ? String(move[field][0] ?? "") : "";
}
function atmosphereRailMotion(moves, robot, time) {
  let previousTarget = "";
  for (const move of moves.filter((move2) => move2.ModuleName === robot).sort((left, right) => Number(left.StartTime) - Number(right.StartTime))) {
    if (Number(move.StartTime) > time) break;
    const target = station(move, "DestStationList") || station(move, "SrcStationList") || station(move, "StationList");
    if (!target) continue;
    if (Number(move.EndTime) > time) {
      const source = Number(move.MoveType) === PRE_TRANS_MOVE ? station(move, "SrcStationList") || previousTarget : previousTarget;
      const preparationFraction = Number(move.MoveType) < PRE_TRANS_MOVE && source !== target ? RAIL_PREPARATION_FRACTION : 0;
      const progress = (time - Number(move.StartTime)) / (Number(move.EndTime) - Number(move.StartTime));
      return {
        source,
        target,
        preparationFraction,
        progress: Number(move.MoveType) === PRE_TRANS_MOVE ? progress : preparationFraction ? Math.min(1, progress / preparationFraction) : 1
      };
    }
    previousTarget = target;
  }
  return { source: previousTarget, target: previousTarget, progress: 1, preparationFraction: 0 };
}

// src/topology_robot_slots.ts
function renderRobotSlotRow(robot, dual, renderSlots, escape3) {
  const arms = robot.arms ?? configuredRobotArms({ Capacity: robot.capacity });
  const combined = dual && robot.environment === "vacuum";
  const slots = (ids) => ids.map((slot) => ({
    slot,
    wafer: robot.slotWafers?.[slot] ?? "",
    processed: robot.processedWafers.includes(robot.slotWafers?.[slot] ?? "")
  }));
  const boards = combined ? `<div class="front-module front-robot-combined"><strong>${escape3(robot.name)}</strong><div class="front-slot-board front-robot-combined-board" style="--front-slot-count:${arms.length}">${arms.map((arm) => `<div class="front-robot-arm-pair" role="group" aria-label="${escape3(arm.name)}">${renderSlots(slots(arm.slots))}</div>`).join("")}</div></div>` : arms.map((arm) => `<div class="front-module"><strong>${escape3(robot.name)}${dual ? "" : ` \xB7 ${escape3(arm.name)}`}</strong><div class="front-slot-board" style="--front-slot-count:${arm.slots.length}" role="group" aria-label="${escape3(robot.name + " " + arm.name)}">${renderSlots(slots(arm.slots))}</div></div>`).join("");
  return `<div class="front-slot-row front-slot-row-robot" data-robot="${escape3(robot.name)}">${boards}</div>`;
}

// src/gantt_execution_compare.ts
var MOVE_STATE_RUNNING = 0;
var MOVE_STATE_DONE = 1;
var MOVE_STATE_ABORTED = 2;
var TIME_TOLERANCE_SECONDS = 1e-6;
function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function finiteNumber(value) {
  if (value === null || value === void 0 || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}
function isExecutionLog(payload) {
  return Array.isArray(payload) && payload.some((entry) => {
    if (!isRecord(entry)) return false;
    return entry.Describe === "AlgOutput" || entry.Describe === "AlgUpdateMove";
  });
}
function pairExecutionNotifications(notifications, warnings) {
  const intervals = [];
  const openByMoveId = /* @__PURE__ */ new Map();
  for (const notification of notifications) {
    const moveId = finiteNumber(notification.MoveID);
    if (moveId === null) continue;
    const moveState = finiteNumber(notification.MoveState);
    const start = finiteNumber(notification.StartTime);
    const end = finiteNumber(notification.EndTime);
    const open = openByMoveId.get(moveId) ?? [];
    if (moveState === MOVE_STATE_RUNNING) {
      const interval = { moveId, start, end: null, aborted: false };
      intervals.push(interval);
      open.push(interval);
      openByMoveId.set(moveId, open);
      continue;
    }
    if (moveState === MOVE_STATE_DONE || moveState === MOVE_STATE_ABORTED) {
      let interval = [...open].reverse().find((candidate) => candidate.end === null);
      if (!interval) {
        interval = { moveId, start, end: null, aborted: false };
        intervals.push(interval);
      }
      if (interval.start === null) interval.start = start;
      interval.end = end;
      interval.aborted = moveState === MOVE_STATE_ABORTED;
      continue;
    }
    const warning = `Unknown MoveState=${String(notification.MoveState)} (MoveID=${moveId})`;
    if (warnings.length < 4 && !warnings.includes(warning)) warnings.push(warning);
  }
  return intervals;
}
function pickPlanVersion(versions, actualStart, used) {
  const available = versions.filter((version) => !used.has(version));
  if (!available.length) return null;
  if (actualStart === null) return available[available.length - 1];
  const before = available.filter((version) => version.planStart <= actualStart + TIME_TOLERANCE_SECONDS).sort((left, right) => right.planStart - left.planStart);
  return before[0] ?? available.sort((left, right) => left.planStart - right.planStart)[0];
}
function reconstructExecutionLog(entries) {
  if (!isExecutionLog(entries)) return null;
  let scheduleTime = 0;
  const generations = [];
  const notifications = [];
  const recomputePoints = [];
  const warnings = [];
  for (const entry of entries) {
    if (!isRecord(entry)) continue;
    const describe = String(entry.Describe ?? "");
    if (describe === "AlgSchedule") {
      scheduleTime = finiteNumber(entry.SimTime) ?? 0;
    } else if (describe === "AlgOutput") {
      const information = isRecord(entry.Info) ? entry.Info : {};
      if (Array.isArray(information.MoveList)) {
        generations.push({ scheduleTime, moves: information.MoveList.filter(isRecord) });
      }
    } else if (describe === "AlgUpdateMove") {
      if (isRecord(entry.Info)) notifications.push(entry.Info);
    } else if (describe === "RecomputeControl") {
      const information = isRecord(entry.Info) ? entry.Info : {};
      const recompute = isRecord(information.RecomputeInfo) ? information.RecomputeInfo : {};
      const time = finiteNumber(recompute.CurrentTime) ?? finiteNumber(entry.SimTime);
      if (time !== null) {
        recomputePoints.push({
          Time: time,
          EffectiveTime: finiteNumber(recompute.EffectiveTime) ?? time,
          ScheduleStartTime: finiteNumber(recompute.ScheduleStartTime) ?? time,
          RecoveryEndTime: finiteNumber(recompute.RecoveryEndTime) ?? finiteNumber(recompute.EffectiveTime) ?? time,
          Index: recomputePoints.length + 1,
          Reason: String(recompute.Reason ?? "\u91CD\u7B97")
        });
      }
    }
  }
  if (!generations.length) return null;
  const records = [];
  const versionsByMoveId = /* @__PURE__ */ new Map();
  generations.forEach((generation, generationIndex) => {
    const cutoff = generations[generationIndex + 1]?.scheduleTime ?? Number.POSITIVE_INFINITY;
    for (const raw of generation.moves) {
      const planStart = finiteNumber(raw.StartTime);
      const planEnd = finiteNumber(raw.EndTime);
      if (planStart === null || planEnd === null) continue;
      if (Number.isFinite(cutoff) && !(planStart < cutoff - TIME_TOLERANCE_SECONDS)) continue;
      const moveId = finiteNumber(raw.MoveID) ?? Number.NaN;
      const record3 = {
        raw,
        rawIndex: records.length,
        generation: generationIndex + 1,
        moveId,
        planStart,
        planEnd,
        actualStart: null,
        actualEnd: null,
        actualEndKnown: false,
        executed: false,
        aborted: false
      };
      records.push(record3);
      if (Number.isFinite(moveId)) {
        const versions = versionsByMoveId.get(moveId) ?? [];
        versions.push(record3);
        versionsByMoveId.set(moveId, versions);
      }
    }
  });
  const intervals = pairExecutionNotifications(notifications, warnings).sort((left, right) => (left.start ?? Number.POSITIVE_INFINITY) - (right.start ?? Number.POSITIVE_INFINITY));
  const used = /* @__PURE__ */ new Set();
  const unmatchedExecutions = [];
  for (const interval of intervals) {
    const target = pickPlanVersion(versionsByMoveId.get(interval.moveId) ?? [], interval.start, used);
    if (!target) {
      unmatchedExecutions.push(interval);
      continue;
    }
    used.add(target);
    target.actualStart = interval.start;
    target.actualEnd = interval.end;
    target.actualEndKnown = interval.end !== null;
    target.executed = true;
    target.aborted = interval.aborted;
  }
  records.sort((left, right) => left.planStart - right.planStart || left.moveId - right.moveId);
  records.forEach((record3, index) => {
    record3.rawIndex = index;
  });
  return { records, recomputePoints, warnings, unmatchedExecutions };
}

// src/replay_log_context.ts
function record(value) {
  return value && typeof value === "object" && !Array.isArray(value) ? value : null;
}
function replayCommittedGenerations(updates, moves) {
  const byTime = /* @__PURE__ */ new Map();
  for (const update of updates) {
    const time = Number(update.CurrentTime);
    if (Number.isFinite(time) && time >= 0) byTime.set(time, update);
  }
  const published = [...byTime.entries()].sort((left, right) => left[0] - right[0]);
  return published.map(([time, plan], index) => {
    const cutoff = published[index + 1]?.[0] ?? Number.POSITIVE_INFINITY;
    return { time, plan: structuredClone(plan), moves: structuredClone(moves.filter((move) => Number(move.StartTime) >= time && Number(move.StartTime) < cutoff)) };
  });
}
function replayLogContext(entries, topology) {
  const updates = [];
  const generations = [];
  let currentUpdate = null;
  let currentTime = 0;
  for (const entry of entries) {
    const info = record(entry.Info);
    if (!info) continue;
    if (entry.Describe === "AlgSchedule") {
      const value = Number(info.CurrentTime ?? entry.SimTime ?? 0);
      currentTime = Number.isFinite(value) ? value : 0;
      currentUpdate = structuredClone(info);
      currentUpdate.CurrentTime = currentTime;
      if (!updates.length && topology) {
        currentUpdate.Stations ??= structuredClone(topology.Stations);
        currentUpdate.Robots ??= structuredClone(topology.Robots);
      }
      updates.push(currentUpdate);
    } else if (entry.Describe === "AlgOutput" && Array.isArray(info.MoveList)) {
      const generation = { time: currentTime, moves: structuredClone(info.MoveList), plan: currentUpdate };
      const previous = generations.findIndex((item) => item.time === currentTime);
      if (previous >= 0) generations[previous] = generation;
      else generations.push(generation);
    }
  }
  const plan = topology && updates.length ? {
    device: structuredClone(topology),
    rounds: [],
    strategy: ""
  } : null;
  return { plan, updates, generations };
}

// src/replay_wafer_destinations.ts
var PICK_TYPES2 = /* @__PURE__ */ new Set([0, 2]);
var PLACE_TYPES = /* @__PURE__ */ new Set([1, 3]);
var SWAP_TYPE2 = 4;
var PROCESS_TYPE = 9;
var TIME_TOLERANCE2 = 1e-6;
var materialTimelines = /* @__PURE__ */ new WeakMap();
function list(value) {
  return Array.isArray(value) ? value : [];
}
function record2(value) {
  return value && typeof value === "object" && !Array.isArray(value) ? value : null;
}
function stationAt(move, field, index) {
  const entries = list(move[field]);
  return String(entries[index] ?? (entries.length === 1 ? entries[0] : "") ?? "");
}
function materialTimeline(moves, wafer) {
  let timelines = materialTimelines.get(moves);
  if (!timelines) {
    timelines = /* @__PURE__ */ new Map();
    for (const move of moves) for (const material of replayMoveMaterials(move)) {
      const timeline = timelines.get(material.wafer) ?? { starts: [], ends: [] };
      timeline.starts.push({ move, material });
      timeline.ends.push({ move, material });
      timelines.set(material.wafer, timeline);
    }
    for (const timeline of timelines.values()) {
      timeline.starts.sort((a, b) => Number(b.move.StartTime ?? b.move.EndTime ?? 0) - Number(a.move.StartTime ?? a.move.EndTime ?? 0) || Number(b.move.MoveID ?? 0) - Number(a.move.MoveID ?? 0));
      timeline.ends.sort((a, b) => Number(b.move.EndTime ?? 0) - Number(a.move.EndTime ?? 0) || Number(b.move.MoveID ?? 0) - Number(a.move.MoveID ?? 0));
    }
    materialTimelines.set(moves, timelines);
  }
  return timelines.get(wafer) ?? { starts: [], ends: [] };
}
function replayMoveMaterials(move) {
  const swap = Number(move.MoveType) === SWAP_TYPE2;
  const receiveCount = list(move.RecvMatList).length;
  const groups = swap ? [
    { field: "RecvMatList", steps: "RecvMatStepIDList", direction: "receive", offset: 0 },
    { field: "SendMatList", steps: "SendMatStepIDList", direction: "send", offset: receiveCount }
  ] : [{ field: "MatIDList", steps: "StepIDList", direction: "material", offset: 0 }];
  return groups.flatMap((group) => list(move[group.field]).map((wafer, index) => {
    const commonIndex = group.offset + index;
    const pick = PICK_TYPES2.has(Number(move.MoveType));
    return {
      wafer: String(wafer),
      taskId: String(list(move.TaskID)[commonIndex] ?? ""),
      pjobName: String(list(move.PJobName)[commonIndex] ?? ""),
      stepId: String(list(move[group.steps])[index] ?? ""),
      index: commonIndex,
      direction: group.direction,
      station: swap ? stationAt(move, "StationList", index) : stationAt(move, pick ? "SrcStationList" : PLACE_TYPES.has(Number(move.MoveType)) ? "DestStationList" : "StationList", index) || (!pick && !PLACE_TYPES.has(Number(move.MoveType)) ? String(move.ModuleName ?? "") : ""),
      slot: Number(list(move[swap ? group.direction === "receive" ? "StnSendSlotList" : "StnRecvSlotList" : pick ? "SrcSlotList" : PLACE_TYPES.has(Number(move.MoveType)) ? "DestSlotList" : "SlotList"])[index] ?? 0),
      robotSlot: Number(list(move[swap ? group.direction === "receive" ? "RecvSlotList" : "SendSlotList" : "RobotSlotList"])[index] ?? 0)
    };
  }));
}
function replayMaterialInstanceKey(material) {
  return JSON.stringify([material.wafer, material.taskId, material.pjobName]);
}
function sameReplayMaterialInstance(left, right) {
  return left.wafer === right.wafer && (!left.taskId || !right.taskId || left.taskId === right.taskId) && (!left.pjobName || !right.pjobName || left.pjobName === right.pjobName);
}
function replayGenerationAtTime(input) {
  let selected = null;
  for (const generation of input.generations ?? []) {
    if (generation.time <= input.snapshot.time + TIME_TOLERANCE2 && (!selected || generation.time >= selected.time)) selected = generation;
  }
  return selected;
}
function replayWaferInstance(input, wafer) {
  const time = input.snapshot.time;
  const current = replayGenerationAtTime(input);
  const started = materialTimeline(input.moves, wafer).starts.find((row) => Number(row.move.StartTime ?? row.move.EndTime ?? 0) <= time + TIME_TOLERANCE2);
  let selected = started?.material;
  const publishedMaterial = list(current?.plan?.Materials ?? input.plan?.Materials).map(record2).filter(Boolean).find((row) => String(row.ID ?? row.MatID ?? row.Name ?? "") === wafer);
  if (publishedMaterial && (!started || current && Number(started.move.StartTime ?? 0) < current.time)) {
    selected = {
      wafer,
      taskId: String(publishedMaterial.TaskID ?? selected?.taskId ?? ""),
      pjobName: String(publishedMaterial.PJobName ?? selected?.pjobName ?? ""),
      stepId: String(publishedMaterial.StepID ?? ""),
      index: 0,
      direction: "material",
      station: String(publishedMaterial.CurrentModuleName ?? ""),
      slot: Number(publishedMaterial.SlotID ?? 0),
      robotSlot: 0
    };
  }
  if (!selected) {
    const future = materialTimeline(current?.moves ?? (input.generations?.length ? [] : input.moves), wafer).starts;
    selected = future.at(-1)?.material;
  }
  return selected ?? { wafer, taskId: "", pjobName: "", stepId: "", index: 0, direction: "material", station: "", slot: 0, robotSlot: 0 };
}
function embeddedRoute(plan, material) {
  const match = list(plan?.Materials).map(record2).find((row) => row && String(row.ID ?? row.MatID ?? row.Name ?? "") === material.wafer && (!material.taskId || !row.TaskID || String(row.TaskID) === material.taskId));
  const materialRoute = record2(match?.Route);
  if (materialRoute) return materialRoute;
  const job = list(plan?.ProcessJobs).map(record2).find((row) => row && (String(row.JobName ?? row.PJobName ?? row.Name ?? "") === material.pjobName || list(row.MatList).map(String).includes(material.wafer)));
  return record2(job?.OriginRoute) ?? record2(job?.Route);
}
function stationCandidates(route, stepId, device) {
  const stages = list(route?.stages ?? route?.RouteSteps).map(record2).filter(Boolean);
  const id = (stage) => String(stage.stepId ?? stage.StepID ?? "");
  const currentIndex = stages.findIndex((stage) => id(stage) === stepId);
  if (currentIndex < 0) return [];
  const nextIds = (stage) => list(stage.postStepIds ?? stage.PostStepID).map(String);
  const direct = nextIds(stages[currentIndex]);
  const queue = direct.length ? direct : stages[currentIndex + 1] ? [id(stages[currentIndex + 1])] : [];
  const visited = /* @__PURE__ */ new Set();
  const stations = /* @__PURE__ */ new Set();
  while (queue.length) {
    const step = queue.shift();
    if (visited.has(step)) continue;
    visited.add(step);
    const stage = stages.find((row) => id(row) === step);
    if (!stage) continue;
    const resources = list(stage.visits ?? stage.Visits).map(record2).map((visit) => String(visit?.stationName ?? visit?.ModuleName ?? visit?.StationName ?? "")).filter(Boolean);
    const knownStations = resources.filter((name) => !device?.Robots?.[name]);
    if (knownStations.length) knownStations.forEach((name) => stations.add(name));
    else queue.push(...nextIds(stage));
  }
  return [...stations];
}
function isReplayInventoryPort(module2, device) {
  const stationType = String(device?.Stations?.[module2.name]?.Type || module2.type || "").trim().toLowerCase();
  return ["loadport", "dummyport"].includes(stationType) || Boolean(module2.loadPortSlots.length) || !stationType && /^(LP\d*|P\d+|.*PORT)$/i.test(module2.name);
}
function projectReplayWaferDestinations(input) {
  const result = /* @__PURE__ */ new Map();
  const time = input.snapshot.time;
  const generation = replayGenerationAtTime(input);
  const scheduled = [...input.snapshot.activeMoves, ...generation?.moves ?? (input.generations?.length ? [] : input.moves)].filter((move) => Number(move.EndTime ?? 0) > time + TIME_TOLERANCE2).sort((a, b) => Number(a.StartTime ?? 0) - Number(b.StartTime ?? 0) || Number(a.MoveID ?? 0) - Number(b.MoveID ?? 0));
  const placements = /* @__PURE__ */ new Map();
  for (const move of scheduled) {
    const type = Number(move.MoveType);
    if (!PLACE_TYPES.has(type) && type !== SWAP_TYPE2) continue;
    for (const material of replayMoveMaterials(move)) {
      if (type === SWAP_TYPE2 && material.direction !== "send" || !material.station || input.device?.Robots?.[material.station]) continue;
      const rows = placements.get(material.wafer) ?? [];
      rows.push(material);
      placements.set(material.wafer, rows);
    }
  }
  const locations = /* @__PURE__ */ new Map();
  for (const item of [...input.snapshot.modules, ...input.snapshot.robots]) item.wafers.forEach((wafer) => locations.set(wafer, item.name));
  for (const [wafer, location] of locations) {
    const material = replayWaferInstance(input, wafer);
    const completed = materialTimeline(input.moves, wafer).ends.filter((row) => Number(row.move.EndTime ?? 0) <= time + TIME_TOLERANCE2 && sameReplayMaterialInstance(material, row.material));
    const last = completed.find((row) => PICK_TYPES2.has(Number(row.move.MoveType)) || PLACE_TYPES.has(Number(row.move.MoveType)) || Number(row.move.MoveType) === SWAP_TYPE2);
    const confirmedStep = completed.find((row) => row.material.stepId)?.material.stepId ?? publishedStep(input, material);
    const base = {
      wafer,
      taskId: material.taskId,
      pjobName: material.pjobName,
      stepId: confirmedStep,
      instanceKey: replayMaterialInstanceKey(material),
      station: "",
      candidates: []
    };
    const placement = placements.get(wafer)?.find((row) => sameReplayMaterialInstance(material, row));
    const station2 = placement?.station ?? "";
    const stationSlot = placement?.slot ?? 0;
    if (station2) {
      result.set(wafer, { ...base, label: station2, station: station2, stationSlot, status: "confirmed" });
      continue;
    }
    const module2 = input.snapshot.modules.find((item) => item.name === location);
    if (module2 && isReplayInventoryPort(module2, input.device) && (module2.processedWafers.includes(wafer) || last && (PLACE_TYPES.has(Number(last.move.MoveType)) || last.material.direction === "send") && last.material.station === location)) {
      result.set(wafer, { ...base, label: "", status: "complete" });
      continue;
    }
    const route = embeddedRoute(generation?.plan ?? input.plan, material) ?? input.resolveRoute?.(material.pjobName, time) ?? null;
    const candidates = stationCandidates(route, confirmedStep, input.device);
    result.set(wafer, {
      ...base,
      label: candidates.length ? "\u5F85\u5B9A" : "\u672A\u77E5",
      candidates,
      status: candidates.length ? "pending" : "unknown"
    });
  }
  return result;
}
function publishedStep(input, material) {
  const plan = replayGenerationAtTime(input)?.plan ?? input.plan;
  const state = list(plan?.Materials).map(record2).find((row) => row && String(row.ID ?? row.MatID ?? row.Name ?? "") === material.wafer && (!material.taskId || !row.TaskID || String(row.TaskID) === material.taskId));
  return state?.StepID === void 0 ? "" : String(state.StepID);
}
function replayWaferWaitingSeconds(input, wafer, station2) {
  const module2 = input.snapshot.modules.find((item) => item.name === station2);
  if (!module2?.wafers.includes(wafer)) return null;
  const material = replayWaferInstance(input, wafer);
  const completed = materialTimeline(input.moves, wafer).ends.filter(({ move, material: occurrence }) => Number(move.EndTime) <= input.snapshot.time + TIME_TOLERANCE2 && sameReplayMaterialInstance(material, occurrence));
  const arrival = completed.find(({ move, material: occurrence }) => occurrence.station === station2 && (PLACE_TYPES.has(Number(move.MoveType)) || occurrence.direction === "send"));
  const arrivalTime = Number(arrival?.move.EndTime ?? Number.NEGATIVE_INFINITY);
  const finishes = completed.filter(({ move }) => Number(move.MoveType) === PROCESS_TYPE && move.ModuleName === station2 && Number(move.EndTime) >= arrivalTime).map(({ move }) => Number(move.EndTime));
  if (input.snapshot.activeMoves.some((move) => Number(move.MoveType) === PROCESS_TYPE && move.ModuleName === station2 && replayMoveMaterials(move).some((row) => sameReplayMaterialInstance(material, row)))) return null;
  return finishes.length ? Math.max(0, input.snapshot.time - Math.max(...finishes)) : null;
}

// src/replay_object_inspector.ts
var TIME_TOLERANCE3 = 1e-6;
var PICK_TYPES3 = /* @__PURE__ */ new Set([0, 2]);
var STATUS_LABELS = {
  idle: "\u7A7A\u95F2",
  occupied: "\u5DF2\u8F7D\u7247",
  door: "\u95E8\u52A8\u4F5C",
  transfer: "\u4F20\u8F93\u4E2D",
  processing: "\u52A0\u5DE5\u4E2D",
  cleaning: "\u6E05\u6D01\u4E2D",
  environment: "\u73AF\u5883\u5207\u6362",
  closed: "\u5173\u95ED",
  opening: "\u5F00\u95E8\u4E2D",
  open: "\u5F00\u542F",
  closing: "\u5173\u95E8\u4E2D",
  doorless: "\u65E0\u95E8",
  enabled: "\u4F7F\u80FD",
  "physical-blocked": "\u7269\u7406\u62E6\u622A",
  "deadlock-blocked": "\u6B7B\u9501\u89C4\u5219\u62E6\u622A"
};
var MOVE_NAMES = {
  0: "\u53D6\u7247",
  1: "\u653E\u7247",
  2: "\u591A\u7247\u53D6\u7247",
  3: "\u591A\u7247\u653E\u7247",
  4: "\u6362\u7247",
  5: "\u8F6C\u4F4D",
  6: "\u5F00\u95E8",
  7: "\u5173\u95E8",
  8: "\u540E\u7F6E\u5B8C\u6210",
  9: "\u52A0\u5DE5",
  10: "\u73AF\u5883\u5207\u6362",
  11: "\u5BF9\u51C6",
  12: "\u62BD\u6C14",
  13: "\u5145\u6C14",
  14: "\u6E05\u6D01"
};
function escape2(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[character]);
}
function seconds(value) {
  return `${Math.max(0, value).toFixed(1)} s`;
}
function replayObjectKey(selection) {
  return JSON.stringify(selection.kind === "wafer" ? [selection.kind, selection.wafer ?? "", selection.instanceKey ?? ""] : [selection.kind, selection.name ?? "", selection.kind === "slot" ? selection.slot ?? 0 : 0]);
}
function replayObjectIsCurrent(input, selection) {
  if (selection.kind !== "wafer") return true;
  if (!selection.wafer) return false;
  return !selection.instanceKey || selection.instanceKey === replayMaterialInstanceKey(replayWaferInstance(input, selection.wafer));
}
function selectedMaterial(input, selection) {
  if (!selection.wafer) return null;
  const material = replayWaferInstance(input, selection.wafer);
  if (!selection.instanceKey || replayMaterialInstanceKey(material) === selection.instanceKey) return material;
  const saved = input.moves.flatMap(replayMoveMaterials).find((row) => replayMaterialInstanceKey(row) === selection.instanceKey);
  return saved ?? null;
}
function replayMoveMatchesObject(input, move, selection) {
  const materials = replayMoveMaterials(move);
  if (selection.kind === "wafer") {
    const material = selectedMaterial(input, selection);
    return Boolean(material && materials.some((row) => sameReplayMaterialInstance(material, row)));
  }
  if (selection.kind === "slot") return materials.some((row) => row.station === selection.name && row.slot === selection.slot || move.ModuleName === selection.name && row.robotSlot === selection.slot);
  return move.ModuleName === selection.name || materials.some((row) => row.station === selection.name) || ["SrcStationList", "DestStationList", "StationList"].some((field) => Array.isArray(move[field]) && move[field].map(String).includes(selection.name ?? ""));
}
function replayObjectEvents(input, selection) {
  const events = input.moves.filter((move) => replayMoveMatchesObject(input, move, selection)).flatMap((move) => {
    const label = MOVE_NAMES[Number(move.MoveType)] ?? `\u52A8\u4F5C ${move.MoveType}`;
    return ["start", "end"].map((boundary) => ({
      time: Number(move[boundary === "start" ? "StartTime" : "EndTime"]),
      moveId: Number(move.MoveID ?? 0),
      label: `${label}${boundary === "start" ? "\u5F00\u59CB" : "\u7ED3\u675F"}`,
      boundary
    }));
  }).filter((event) => Number.isFinite(event.time)).sort((a, b) => a.time - b.time || a.moveId - b.moveId);
  const time = input.snapshot.time;
  return {
    events,
    previousEvent: events.filter((event) => event.time < time - TIME_TOLERANCE3).at(-1) ?? null,
    nextEvent: events.find((event) => event.time > time + TIME_TOLERANCE3) ?? null
  };
}
function replayActionMatchesObject(action, selection) {
  if (selection.kind === "wafer") return action.materialIds.includes(selection.wafer ?? "");
  if (selection.kind === "slot") return action.source === selection.name && action.sourceSlot === selection.slot || action.destination === selection.name && action.destinationSlot === selection.slot;
  return [action.robot, action.source, action.destination].includes(selection.name ?? "");
}
function waferLocation(input, wafer) {
  for (const module2 of input.snapshot.modules) {
    if (!module2.wafers.includes(wafer)) continue;
    const slots = [...module2.loadPortSlots, ...module2.loadLockSlots, ...module2.processSlots ?? []];
    return { name: module2.name, slot: slots.find((row) => row.wafer === wafer)?.slot ?? 0 };
  }
  for (const robot of input.snapshot.robots) {
    if (robot.wafers.includes(wafer)) return {
      name: robot.name,
      slot: Number(Object.entries(robot.slotWafers ?? {}).find(([, material]) => material === wafer)?.[0] ?? 0)
    };
  }
  return null;
}
function projectReplayObjectDetails(input, selection) {
  const snapshot = input.snapshot;
  const destinations = input.destinations ?? projectReplayWaferDestinations(input);
  const currentObject = replayObjectIsCurrent(input, selection);
  const fields = [];
  const add = (label, value) => {
    if (value !== void 0 && value !== null && value !== "") fields.push({ label, value: String(value) });
  };
  const module2 = snapshot.modules.find((item) => item.name === selection.name);
  const robot = snapshot.robots.find((item) => item.name === selection.name);
  let title = selection.name ?? "\u5BF9\u8C61\u4FE1\u606F";
  let summary = "";
  let wafers = [];
  if (selection.kind === "wafer") {
    const wafer = selection.wafer ?? "";
    title = snapshot.waferOrigins[wafer] || wafer;
    const destination = destinations.get(wafer);
    const sameInstance = currentObject;
    const location = sameInstance ? waferLocation(input, wafer) : null;
    add("\u5F53\u524D\u4F4D\u7F6E", location ? `${location.name}${location.slot ? `.${location.slot}` : ""}` : "\u5F53\u524D\u5B9E\u4F8B\u672A\u5728\u673A");
    add("MatID", wafer);
    const material = selectedMaterial(input, selection);
    add("Task / PJob", [material?.taskId, material?.pjobName].filter(Boolean).join(" / "));
    add("\u5F53\u524D Step", sameInstance ? destination?.stepId : material?.stepId);
    add("\u4E0B\u4E00\u7AD9", sameInstance ? destination?.label ?? "\u672A\u77E5" : "\u672A\u77E5");
    if (sameInstance && destination?.candidates.length) add("\u5019\u9009\u7AD9\u70B9", destination.candidates.join(" / "));
    if (location) wafers = [wafer];
    summary = location ? `\u6676\u5706 ${title} \xB7 ${location.name}` : `\u6676\u5706 ${title} \xB7 \u5F53\u524D\u5B9E\u4F8B\u672A\u5728\u673A`;
  } else if (selection.kind === "slot") {
    title = `${selection.name}.${selection.slot}`;
    const slot = module2 ? [...module2.loadPortSlots, ...module2.loadLockSlots, ...module2.processSlots ?? []].find((row) => row.slot === selection.slot) : null;
    const wafer = slot?.wafer || (robot?.slotWafers ?? {})[selection.slot ?? 0] || "";
    add("\u5360\u4F4D", wafer ? snapshot.waferOrigins[wafer] || wafer : "\u7A7A\u69FD");
    if (wafer) {
      wafers = [wafer];
      add("\u4E0B\u4E00\u7AD9", destinations.get(wafer)?.label ?? "\u672A\u77E5");
    }
    const arm = robot?.arms?.find((row) => row.slots.includes(selection.slot ?? 0));
    if (arm) add("\u7269\u7406\u81C2", `${arm.name} \xB7 ${arm.enabled ? "\u542F\u7528" : "\u7981\u7528"}`);
    summary = `${title} \xB7 ${wafer ? "\u6709\u7247" : "\u7A7A\u69FD"}`;
  } else if (module2) {
    add("\u72B6\u6001", STATUS_LABELS[module2.status] ?? module2.status);
    add("\u95E8", module2.loadLockDoors ? `\u4E0A\u4FA7 ${STATUS_LABELS[module2.loadLockDoors.top]} / \u4E0B\u4FA7 ${STATUS_LABELS[module2.loadLockDoors.bottom]}` : STATUS_LABELS[module2.door]);
    add("\u73AF\u5883", module2.environment);
    add("\u5360\u4F4D", `${module2.wafers.length} / ${module2.slotCapacity}`);
    wafers = module2.wafers;
    add("\u6676\u5706", wafers.map((wafer) => snapshot.waferOrigins[wafer] || wafer).join(" / "));
    summary = `${title} \xB7 ${STATUS_LABELS[module2.status] ?? module2.status}`;
  } else if (robot) {
    add("\u72B6\u6001", robot.busy ? "\u6267\u884C\u4E2D" : "\u5F85\u547D");
    add("\u5F53\u524D\u52A8\u4F5C", robot.activeMoveName);
    add("\u642C\u8FD0", [robot.source, robot.target].filter(Boolean).join(" \u2192 "));
    add("\u81C2\u69FD", robot.arms?.map((arm) => `${arm.name}${arm.enabled ? "" : "\uFF08\u7981\u7528\uFF09"}: ${arm.slots.map((slot) => `${slot}=${snapshot.waferOrigins[robot.slotWafers?.[slot] ?? ""] || robot.slotWafers?.[slot] || "\u7A7A"}`).join(", ")}`).join("\uFF1B"));
    wafers = robot.wafers;
    summary = `${title} \xB7 ${robot.busy ? "\u6267\u884C\u4E2D" : "\u5F85\u547D"}`;
  } else {
    summary = `${title} \xB7 \u5F53\u524D\u65E0\u5BF9\u8C61\u72B6\u6001`;
  }
  const active = currentObject ? snapshot.activeMoves.filter((move) => replayMoveMatchesObject(input, move, selection)) : [];
  if (active.length) add("\u8FDB\u884C\u4E2D", active.map((move) => `${MOVE_NAMES[Number(move.MoveType)] ?? move.MoveType} \xB7 \u5269\u4F59 ${seconds(Number(move.EndTime) - snapshot.time)}`).join("\uFF1B"));
  for (const wafer of wafers) {
    const location = waferLocation(input, wafer);
    const chamber = snapshot.modules.find((item) => item.name === location?.name);
    if (!chamber) continue;
    const waiting = replayWaferWaitingSeconds(input, wafer, location.name);
    if (waiting === null) continue;
    const picking = active.some((move) => (PICK_TYPES3.has(Number(move.MoveType)) || Number(move.MoveType) === 4) && replayMoveMaterials(move).some((row) => row.wafer === wafer && row.direction !== "send"));
    if (picking) {
      add("\u4EA4\u63A5", `${snapshot.waferOrigins[wafer] || wafer} \u6B63\u5728\u53D6\u7247`);
      continue;
    }
    add("\u5F85\u53D6\u7247", `${snapshot.waferOrigins[wafer] || wafer} \xB7 \u5DF2\u7B49\u5F85 ${seconds(waiting)}`);
  }
  const relatedActions = currentObject ? (input.decision?.actionDiagnostics ?? []).filter((action) => replayActionMatchesObject(action, selection)) : [];
  if (!currentObject) add("\u52A8\u4F5C\u8BCA\u65AD", "\u6240\u9009\u5B9E\u4F8B\u672A\u5728\u673A\uFF0C\u5F53\u524D\u52A8\u4F5C\u4E0D\u5C5E\u4E8E\u8BE5\u5B9E\u4F8B");
  else if (input.decision?.actionDiagnosticsSource === "algorithm") {
    add("\u5173\u8054\u52A8\u4F5C", `\u4F7F\u80FD ${relatedActions.filter((action) => action.status === "enabled").length} \xB7 \u62E6\u622A ${relatedActions.filter((action) => action.status !== "enabled").length}`);
    const reasons = [...new Set(relatedActions.filter((action) => action.status !== "enabled" && action.reason).map((action) => action.reason))];
    if (reasons.length) add("\u5DF2\u77E5\u62E6\u622A", reasons.join("\uFF1B"));
    add("\u8BCA\u65AD\u65F6\u523B", `${seconds(input.decision.time)}\uFF08\u5B8C\u6210\u8FB9\u754C\uFF09`);
  } else add("\u52A8\u4F5C\u8BCA\u65AD", input.decision ? "\u5F53\u524D\u7B97\u6CD5\u672A\u63D0\u4F9B\u52A8\u4F5C\u8BCA\u65AD" : "\u67E5\u8BE2\u672A\u5F00\u542F\u6216\u672A\u52A0\u8F7D");
  const events = replayObjectEvents(input, selection);
  return {
    key: replayObjectKey(selection),
    selection,
    title,
    time: snapshot.time,
    summary,
    fields,
    relatedActions,
    previousEvent: events.previousEvent,
    nextEvent: events.nextEvent
  };
}
function renderReplayObjectDetails(details, filtered = false) {
  const eventButton = (event, direction) => `<button type="button" data-replay-seek="${event?.time ?? ""}"${event ? "" : " disabled"} title="${escape2(event ? `${event.label} \xB7 ${seconds(event.time)}` : "\u6CA1\u6709\u76F8\u5173\u4E8B\u4EF6")}">${direction}</button>`;
  return `<section class="replay-object-details" aria-label="${escape2(details.title)} \u5BF9\u8C61\u4FE1\u606F"><header class="replay-object-heading"><h3>${escape2(details.title)}</h3><time>${seconds(details.time)}</time><button type="button" data-replay-clear aria-label="\u5173\u95ED\u5BF9\u8C61\u4FE1\u606F">\xD7</button></header>
    <dl>${details.fields.map((field) => `<div><dt>${escape2(field.label)}</dt><dd>${escape2(field.value)}</dd></div>`).join("")}</dl>
    <footer>${eventButton(details.previousEvent, "\u4E0A\u4E00\u4E8B\u4EF6")}${eventButton(details.nextEvent, "\u4E0B\u4E00\u4E8B\u4EF6")}<button type="button" data-replay-filter aria-pressed="${filtered}">${filtered ? "\u663E\u793A\u5168\u90E8\u52A8\u4F5C" : "\u4EC5\u770B\u5173\u8054\u52A8\u4F5C"}</button></footer></section>`;
}
function selectionFromElement(element, input) {
  const kind = element.dataset.replayKind;
  if (!["module", "robot", "slot", "wafer"].includes(kind)) return null;
  const selection = {
    kind,
    name: element.dataset.replayName,
    slot: Number(element.dataset.replaySlot ?? 0),
    wafer: element.dataset.replayWafer
  };
  if (kind === "wafer" && selection.wafer) selection.instanceKey = replayMaterialInstanceKey(replayWaferInstance(input, selection.wafer));
  return selection;
}
function applyReplayObjectSelection(root, input, selection) {
  const location = selection?.kind === "wafer" && selection.wafer ? waferLocation(input, selection.wafer) : null;
  const sameInstance = selection?.kind === "wafer" && replayObjectIsCurrent(input, selection);
  const destination = sameInstance && selection?.wafer ? projectReplayWaferDestinations(input).get(selection.wafer) : null;
  const nextStation = destination?.station;
  const selectedSlotModule = selection?.kind === "slot" ? input.snapshot.modules.find((module2) => module2.name === selection.name) : null;
  const selectedSlotRobot = selection?.kind === "slot" ? input.snapshot.robots.find((robot) => robot.name === selection.name) : null;
  const selectedSlotWafer = selection?.kind === "slot" ? [
    ...selectedSlotModule?.loadPortSlots ?? [],
    ...selectedSlotModule?.loadLockSlots ?? [],
    ...selectedSlotModule?.processSlots ?? []
  ].find((slot) => slot.slot === selection.slot)?.wafer || selectedSlotRobot?.slotWafers?.[selection.slot ?? 0] || "" : "";
  for (const element of Array.from(root.querySelectorAll("[data-replay-kind]"))) {
    const kind = element.dataset.replayKind;
    const name = element.dataset.replayName;
    const slot = Number(element.dataset.replaySlot ?? 0);
    const wafer = element.dataset.replayWafer;
    let selected = false;
    if (selection) {
      if (selection.kind === "wafer") selected = sameInstance && (wafer === selection.wafer || kind === "slot" && name === location?.name && slot === location?.slot);
      else if (selection.kind === "slot") selected = Boolean(name === selection.name && (slot === selection.slot || kind === "module" || kind === "robot") || selectedSlotWafer && kind === "wafer" && wafer === selectedSlotWafer);
      else selected = name === selection.name && kind !== "wafer";
    }
    element.classList.toggle("is-replay-selected", selected);
    const stationWrapper = kind === "module" || kind === "slot" && element.classList.contains("reference-module-position");
    element.classList.toggle("is-replay-current-station", Boolean(sameInstance && stationWrapper && name === location?.name && (kind !== "slot" || !location?.slot || slot === location.slot)));
    element.classList.toggle("is-replay-next-target", Boolean(nextStation && stationWrapper && name === nextStation && (kind !== "slot" || !destination?.stationSlot || slot === destination.stationSlot)));
    element.dataset.replaySelected = String(selected);
    if (element.getAttribute("role") === "button") element.setAttribute("aria-pressed", String(selected));
  }
}
var ReplayObjectInspectorController = class {
  /** 构造只读观察控制器；回放时间与动作筛选由调用方拥有。 */
  constructor(options) {
    this.options = options;
    options.root.addEventListener("click", (event) => this.handleClick(event));
    options.root.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        if (this.selected) {
          this.clear();
          event.preventDefault();
          event.stopPropagation();
        }
        return;
      }
      if (!["Enter", " "].includes(event.key) || !this.input) return;
      const object = event.target.closest("[data-replay-kind]");
      if (!object) return;
      event.preventDefault();
      this.select(selectionFromElement(object, this.input));
    });
  }
  options;
  input = null;
  selected = null;
  filtered = false;
  /** 返回稳定选择副本，避免调用方修改控制器状态。 */
  get selection() {
    return this.selected ? { ...this.selected } : null;
  }
  /** 每帧重新投影选中反馈与卡片；对象键和筛选状态保持不变。 */
  update(input) {
    this.input = input;
    this.render();
  }
  /** 清除对象与关联筛选，空白点击和 Escape 共用相同语义。 */
  clear() {
    const wasFiltered = this.filtered;
    this.selected = null;
    this.filtered = false;
    if (wasFiltered) this.options.onFilter?.(null);
    this.render();
  }
  /** 回放关闭后释放最近一帧的快照与 MoveList。 */
  reset() {
    this.clear();
    this.input = null;
  }
  /** 设置新对象；再次点击同一业务键会清除选择。 */
  select(selection) {
    if (selection && this.selected && replayObjectKey(selection) === replayObjectKey(this.selected)) {
      this.clear();
      return;
    }
    this.selected = selection;
    if (this.filtered) this.options.onFilter?.(selection);
    this.render();
  }
  /** 委托卡片控制与画布点击；工具栏和观察窗口空白不会取消选择。 */
  handleClick(event) {
    if (!this.input) return;
    const target = event.target;
    if (target.closest("[data-replay-clear]")) {
      this.clear();
      return;
    }
    const seek = target.closest("[data-replay-seek]");
    if (seek && seek.dataset.replaySeek !== "" && !seek.hasAttribute("disabled")) {
      this.options.onSeek(Number(seek.dataset.replaySeek));
      return;
    }
    if (target.closest("[data-replay-filter]")) {
      this.filtered = !this.filtered;
      this.options.onFilter?.(this.filtered ? this.selected : null);
      this.render();
      return;
    }
    const object = target.closest("[data-replay-kind]");
    if (object) {
      this.select(selectionFromElement(object, this.input));
      return;
    }
    if (!this.options.panel.contains(target) && target.closest(".topology-unified-canvas")) this.clear();
  }
  /** 只在文本或选中时刻变化时替换卡片，避免无变化帧打断键盘焦点。 */
  render() {
    if (!this.input) return;
    applyReplayObjectSelection(this.options.root, this.input, this.selected);
    this.options.panel.hidden = !this.selected;
    const markup = this.selected ? renderReplayObjectDetails(projectReplayObjectDetails(this.input, this.selected), this.filtered) : "";
    if (this.options.panel.dataset.replayObjectMarkup === markup) return;
    const focus = this.options.panel.ownerDocument.activeElement;
    const attribute = focus && this.options.panel.contains(focus) ? ["data-replay-clear", "data-replay-seek", "data-replay-filter"].find((name) => focus.hasAttribute(name)) : null;
    const focusValue = attribute ? focus.getAttribute(attribute) : null;
    this.options.panel.innerHTML = markup;
    this.options.panel.dataset.replayObjectMarkup = markup;
    if (attribute) {
      const candidates = Array.from(this.options.panel.querySelectorAll(`[${attribute}]`));
      (candidates.find((element) => element.getAttribute(attribute) === focusValue) ?? candidates[0])?.focus({ preventScroll: true });
    }
  }
};

// src/topology_scene_annotations.ts
function annotateReplayTopology(stage, snapshot, destinations, replayInput) {
  const ownerDocument = stage.ownerDocument;
  stage.querySelectorAll(".wafer-next-station, .cooler-slot-occupancy, .topology-waiting-indicator").forEach((node) => node.remove());
  for (const wrapper of Array.from(stage.querySelectorAll(".reference-module-position"))) {
    const name = wrapper.querySelector(".equipment-external-name");
    const module2 = snapshot.modules.find((module3) => module3.name === wrapper.dataset.replayName);
    if (!name || !module2) continue;
    const body = wrapper.querySelector(".equipment-card, .equipment-utility");
    if (body) {
      if (body.dataset.replayWaiting === "true") body.removeAttribute("title");
      body.dataset.replayWaiting = "false";
      const displayedSlot = Number(wrapper.dataset.replaySlot ?? 0);
      const displayedWafers = displayedSlot ? module2.processSlots?.filter((slot) => slot.slot === displayedSlot && slot.wafer).map((slot) => slot.wafer) ?? [] : module2.wafers;
      const waits = replayInput && module2.status === "occupied" ? displayedWafers.map((wafer) => ({ wafer, seconds: replayWaferWaitingSeconds(replayInput, wafer, module2.name) })).filter((row) => row.seconds !== null) : [];
      if (waits.length) {
        body.dataset.replayWaiting = "true";
        body.title = `${module2.name}\uFF1A${waits.map((row) => `${snapshot.waferOrigins[row.wafer] || row.wafer} \u52A0\u5DE5\u5B8C\u6210\uFF0C\u7B49\u5F85\u53D6\u7247 ${row.seconds.toFixed(1)} s`).join("\uFF1B")}`;
        const indicator = stage.ownerDocument.createElement("span");
        indicator.className = "topology-waiting-indicator";
        indicator.title = body.title;
        name.appendChild(indicator);
      }
    }
  }
  for (const wafer of Array.from(stage.querySelectorAll(".wafer-token[data-replay-wafer]"))) {
    const destination = destinations.get(wafer.dataset.replayWafer ?? "");
    if (destination?.status === "complete") continue;
    let wrapper = wafer.parentElement;
    while (wrapper && !wrapper.classList.contains("reference-module-position")) wrapper = wrapper.parentElement;
    const module2 = snapshot.modules.find((item) => item.name === wrapper?.dataset.replayName);
    if (module2 && isReplayInventoryPort(module2, replayInput?.device ?? null) && wafer.classList.contains("wafer-processed")) continue;
    const surface = wafer.querySelector(".wafer-origin-label")?.parentElement;
    if (!surface) continue;
    const next = ownerDocument.createElement("span");
    next.className = "wafer-next-station";
    next.textContent = destination?.label ?? "\u672A\u77E5";
    next.title = destination?.station || (destination?.candidates.length ? `\u5019\u9009\uFF1A${destination.candidates.join("\u3001")}` : "\u4E0B\u4E00\u7AD9\u672A\u77E5");
    surface.appendChild(next);
  }
}

// src/topology_photography.ts
var MAX_TOPOLOGY_PHOTOGRAPHS = 20;
var PICK_MOVE_TYPES = /* @__PURE__ */ new Set([0, 2]);
var POSITION_CHANGE_MOVE_TYPES = /* @__PURE__ */ new Set([0, 1, 2, 3, 4]);
var ZIP_LOCAL_SIGNATURE = 67324752;
var ZIP_CENTRAL_SIGNATURE = 33639248;
var ZIP_END_SIGNATURE = 101010256;
var ZIP_VERSION = 20;
var ZIP_UTF8_FLAG = 2048;
var ZIP_LOCAL_HEADER_BYTES = 30;
var ZIP_CENTRAL_HEADER_BYTES = 46;
var ZIP_END_HEADER_BYTES = 22;
var ZIP_MAXIMUM_UINT16 = 65535;
var ZIP_MAXIMUM_UINT32 = 4294967295;
var ZIP_DOS_EPOCH_DATE = 33;
var CRC32_POLYNOMIAL = 3988292384;
var CRC32_YIELD_BYTES = 1024 * 1024;
var PHOTO_SEQUENCE_MINIMUM_DIGITS = 4;
function finiteNumber2(value, fallback = 0) {
  const result = Number(value);
  return Number.isFinite(result) ? result : fallback;
}
function listValues(value) {
  return Array.isArray(value) ? value : [];
}
function indexedText(move, field, index) {
  const values4 = listValues(move[field]);
  return String(values4[index] ?? values4[0] ?? "");
}
function isLoadPort(name, device) {
  const type = String(device?.Stations?.[name]?.Type ?? "").trim().toLowerCase();
  return type === "loadport" || type === "dummyport" || /DUMMY/i.test(name) && /PORT/i.test(name) || /^(LP\d*|P\d+|.*PORT)$/i.test(name);
}
function inferredReplenishmentTimes(records, device) {
  const ordered = records.map((move, index) => ({
    move,
    start: finiteNumber2(move.StartTime),
    end: Math.max(finiteNumber2(move.StartTime), finiteNumber2(move.EndTime, finiteNumber2(move.StartTime))),
    id: finiteNumber2(move.MoveID, index + 1)
  })).sort((left, right) => left.start - right.start || left.end - right.end || left.id - right.id);
  const slotHistories = /* @__PURE__ */ new Map();
  const generationStarts = /* @__PURE__ */ new Map();
  for (const { move, start } of ordered) {
    if (!PICK_MOVE_TYPES.has(finiteNumber2(move.MoveType, -1))) continue;
    listValues(move.MatIDList).map(String).filter(Boolean).forEach((wafer, index) => {
      const station2 = indexedText(move, "SrcStationList", index);
      const slot = finiteNumber2(indexedText(move, "SrcSlotList", index));
      if (!station2 || !isLoadPort(station2, device) || !Number.isInteger(slot) || slot <= 0) return;
      const tasks = listValues(move.TaskID).map(String).filter(Boolean);
      const jobs = listValues(move.PJobName).map(String).filter(Boolean);
      const task = tasks[index] ?? tasks[0] ?? jobs[index] ?? jobs[0] ?? "";
      const instance = task ? `${wafer}\0${task}` : wafer;
      const slotKey = JSON.stringify([station2, slot]);
      const history = slotHistories.get(slotKey) ?? [];
      let generation = history.indexOf(instance);
      if (generation < 0) {
        generation = history.length;
        history.push(instance);
        slotHistories.set(slotKey, history);
      }
      if (generation === 0) return;
      const generationKey = JSON.stringify([station2, generation]);
      generationStarts.set(generationKey, Math.min(generationStarts.get(generationKey) ?? Infinity, start));
    });
  }
  return [...generationStarts.values()];
}
function photographyCandidateTimes(records, replenishmentTimes, startTime, endTime, device) {
  const end = Math.max(0, finiteNumber2(endTime));
  const start = Math.min(end, Math.max(0, finiteNumber2(startTime)));
  const candidates = /* @__PURE__ */ new Set([start]);
  const addBoundary = (time) => {
    if (Number.isFinite(time) && time > start && time <= end) candidates.add(time);
  };
  for (const move of records) {
    if (!POSITION_CHANGE_MOVE_TYPES.has(finiteNumber2(move.MoveType, -1))) continue;
    const moveStart = finiteNumber2(move.StartTime);
    addBoundary(Math.max(moveStart, finiteNumber2(move.EndTime, moveStart)));
  }
  for (const time of replenishmentTimes) addBoundary(time);
  for (const time of inferredReplenishmentTimes(records, device)) addBoundary(time);
  return [...candidates].sort((left, right) => left - right);
}
function occupiedSlots(slots) {
  return slots.filter((slot) => Boolean(slot.wafer)).map((slot) => [slot.slot, slot.wafer]).sort((left, right) => left[0] - right[0] || left[1].localeCompare(right[1]));
}
function waferPositionSignature(snapshot) {
  const positions = [];
  for (const module2 of snapshot.modules) {
    const slots = module2.loadPortSlots?.length ? module2.loadPortSlots : module2.loadLockSlots?.length ? module2.loadLockSlots : module2.processSlots?.length ? module2.processSlots : null;
    const occupancy = slots ? occupiedSlots(slots) : module2.wafers.filter(Boolean).slice().sort().map((wafer) => [null, wafer]);
    if (occupancy.length) positions.push(["module", module2.name, occupancy]);
  }
  for (const robot of snapshot.robots) {
    const occupancy = robot.slotWafers ? Object.entries(robot.slotWafers).filter(([, wafer]) => Boolean(wafer)).map(([slot, wafer]) => [Number(slot), wafer]).sort((left, right) => Number(left[0]) - Number(right[0]) || left[1].localeCompare(right[1])) : robot.wafers.filter(Boolean).slice().sort().map((wafer) => [null, wafer]);
    if (occupancy.length) positions.push(["robot", robot.name, occupancy]);
  }
  positions.sort((left, right) => left[0].localeCompare(right[0]) || left[1].localeCompare(right[1]));
  return JSON.stringify(positions);
}
function photographyFileName(index, time) {
  const sequence = Math.max(1, Math.trunc(finiteNumber2(index, 1)));
  const seconds2 = Math.max(0, finiteNumber2(time));
  return `topology-${String(sequence).padStart(PHOTO_SEQUENCE_MINIMUM_DIGITS, "0")}-t${seconds2}s.png`;
}
function crc32Table() {
  const table = new Uint32Array(256);
  for (let index = 0; index < table.length; index += 1) {
    let value = index;
    for (let bit = 0; bit < 8; bit += 1) value = value >>> 1 ^ (value & 1 ? CRC32_POLYNOMIAL : 0);
    table[index] = value >>> 0;
  }
  return table;
}
var CRC32_TABLE = crc32Table();
function checkArchiveCancellation(signal) {
  if (signal?.aborted) throw new DOMException("\u7167\u7247\u5F52\u6863\u5DF2\u53D6\u6D88\u3002", "AbortError");
}
async function yieldArchiveWork(signal) {
  await new Promise((resolve) => setTimeout(resolve, 0));
  checkArchiveCancellation(signal);
}
async function crc32(bytes, signal) {
  let value = ZIP_MAXIMUM_UINT32;
  for (let start = 0; start < bytes.byteLength; start += CRC32_YIELD_BYTES) {
    checkArchiveCancellation(signal);
    const end = Math.min(start + CRC32_YIELD_BYTES, bytes.byteLength);
    for (let index = start; index < end; index += 1) {
      value = value >>> 8 ^ CRC32_TABLE[(value ^ bytes[index]) & 255];
    }
    if (end < bytes.byteLength) await yieldArchiveWork(signal);
  }
  return (value ^ ZIP_MAXIMUM_UINT32) >>> 0;
}
function blobBuffer(bytes) {
  const copy = new Uint8Array(bytes.byteLength);
  copy.set(bytes);
  return copy.buffer;
}
function zipFileHeader(central, nameLength, dataLength, checksum, localOffset) {
  const buffer = new ArrayBuffer(central ? ZIP_CENTRAL_HEADER_BYTES : ZIP_LOCAL_HEADER_BYTES);
  const view = new DataView(buffer);
  view.setUint32(0, central ? ZIP_CENTRAL_SIGNATURE : ZIP_LOCAL_SIGNATURE, true);
  if (central) view.setUint16(4, ZIP_VERSION, true);
  const offset = central ? 2 : 0;
  view.setUint16(4 + offset, ZIP_VERSION, true);
  view.setUint16(6 + offset, ZIP_UTF8_FLAG, true);
  view.setUint16(12 + offset, ZIP_DOS_EPOCH_DATE, true);
  view.setUint32(14 + offset, checksum, true);
  view.setUint32(18 + offset, dataLength, true);
  view.setUint32(22 + offset, dataLength, true);
  view.setUint16(26 + offset, nameLength, true);
  if (central) view.setUint32(42, localOffset, true);
  return buffer;
}
async function createPhotographyArchive(files, signal) {
  checkArchiveCancellation(signal);
  if (files.length > ZIP_MAXIMUM_UINT16) throw new Error("\u7167\u7247\u6570\u91CF\u8D85\u51FA\u6807\u51C6 ZIP \u7684 65535 \u5F20\u9650\u5236\u3002");
  const encoder = new TextEncoder();
  const localParts = [];
  const centralParts = [];
  const names = /* @__PURE__ */ new Set();
  let localOffset = 0;
  let centralSize = 0;
  for (const file of files) {
    checkArchiveCancellation(signal);
    const normalizedName = file.name.replace(/\\/g, "/");
    if (!normalizedName || normalizedName.startsWith("/") || /^[A-Za-z]:/.test(normalizedName) || normalizedName.split("/").some((part) => !part || part === "." || part === "..") || normalizedName.includes("\0")) throw new Error("\u7167\u7247\u540D\u79F0\u5FC5\u987B\u662F\u6709\u6548\u7684 ZIP \u76F8\u5BF9\u8DEF\u5F84\u3002");
    if (names.has(normalizedName)) throw new Error("\u7167\u7247\u5F52\u6863\u4E2D\u4E0D\u80FD\u5305\u542B\u91CD\u590D\u540D\u79F0\u3002");
    names.add(normalizedName);
    const name = encoder.encode(normalizedName);
    if (name.byteLength > ZIP_MAXIMUM_UINT16) throw new Error("\u7167\u7247\u540D\u79F0\u8D85\u51FA\u6807\u51C6 ZIP \u7684\u957F\u5EA6\u9650\u5236\u3002");
    const data = file.data instanceof Uint8Array ? new Uint8Array(file.data) : file.data;
    const bytes = data instanceof Uint8Array ? data : new Uint8Array(await data.arrayBuffer());
    checkArchiveCancellation(signal);
    const nextLocalOffset = localOffset + ZIP_LOCAL_HEADER_BYTES + name.byteLength + bytes.byteLength;
    const nextCentralSize = centralSize + ZIP_CENTRAL_HEADER_BYTES + name.byteLength;
    if (bytes.byteLength > ZIP_MAXIMUM_UINT32 || nextLocalOffset + nextCentralSize + ZIP_END_HEADER_BYTES > ZIP_MAXIMUM_UINT32) {
      throw new Error("\u7167\u7247\u5F52\u6863\u8D85\u51FA\u6807\u51C6 ZIP \u7684 4 GiB \u9650\u5236\uFF0C\u8BF7\u7F29\u77ED\u62CD\u6444\u8303\u56F4\u3002");
    }
    const checksum = await crc32(bytes, signal);
    const dataPart = data instanceof Uint8Array ? data.buffer : data;
    localParts.push(
      zipFileHeader(false, name.byteLength, bytes.byteLength, checksum, localOffset),
      blobBuffer(name),
      dataPart
    );
    centralParts.push(zipFileHeader(true, name.byteLength, bytes.byteLength, checksum, localOffset), blobBuffer(name));
    localOffset = nextLocalOffset;
    centralSize = nextCentralSize;
    await yieldArchiveWork(signal);
  }
  checkArchiveCancellation(signal);
  const end = new ArrayBuffer(ZIP_END_HEADER_BYTES);
  const view = new DataView(end);
  view.setUint32(0, ZIP_END_SIGNATURE, true);
  view.setUint16(8, files.length, true);
  view.setUint16(10, files.length, true);
  view.setUint32(12, centralSize, true);
  view.setUint32(16, localOffset, true);
  return new Blob([...localParts, ...centralParts, end], { type: "application/zip" });
}

// src/topology_photography_export.ts
var TOPOLOGY_PHOTO_WIDTH = 1e3;
var PHOTO_PIXEL_SCALE = 2;
var MAX_PHOTOGRAPHY_BYTES = 512 * 1024 * 1024;
var DOWNLOAD_URL_LIFETIME_MS = 6e4;
var XHTML_NAMESPACE = "http://www.w3.org/1999/xhtml";
function topologyPhotographyStyles(root) {
  const sheets = Array.from(root.styleSheets).filter((sheet) => !sheet.href || new URL(sheet.href, root.baseURI).pathname.endsWith("/assets/config_editor.css"));
  const styles = sheets.map((sheet) => Array.from(sheet.cssRules, (rule) => rule.cssText).join("\n")).join("\n");
  if (!styles) throw new Error("\u65E0\u6CD5\u8BFB\u53D6\u62D3\u6251\u6837\u5F0F\uFF0C\u8BF7\u5237\u65B0\u9875\u9762\u540E\u91CD\u8BD5");
  return styles;
}
async function captureTopologyPng(root, markup, styles) {
  const container = root.createElementNS(XHTML_NAMESPACE, "div");
  container.dataset.topologyPhoto = "true";
  container.innerHTML = markup;
  container.querySelectorAll(".topology-status-legend").forEach((legend) => legend.remove());
  const topology = container.querySelector(".reference-grid-canvas");
  if (!topology) throw new Error("\u5F53\u524D\u6CA1\u6709\u53EF\u62CD\u6444\u7684\u8BBE\u5907\u62D3\u6251");
  const height = Number.parseFloat(topology.style.getPropertyValue("--topology-canvas-height"));
  if (!Number.isFinite(height) || height <= 0) throw new Error("\u62D3\u6251\u753B\u9762\u5C3A\u5BF8\u65E0\u6548");
  const view = root.defaultView;
  if (!view) throw new Error("\u5F53\u524D\u6D4F\u89C8\u5668\u65E0\u6CD5\u521B\u5EFA\u62D3\u6251\u7167\u7247");
  container.style.font = view.getComputedStyle(root.body).font;
  const variables = view.getComputedStyle(root.documentElement);
  Array.from(variables).filter((name) => name.startsWith("--")).forEach((name) => container.style.setProperty(name, variables.getPropertyValue(name)));
  container.style.width = `${TOPOLOGY_PHOTO_WIDTH}px`;
  container.style.height = `${height}px`;
  const style = root.createElementNS(XHTML_NAMESPACE, "style");
  style.textContent = `${styles ?? topologyPhotographyStyles(root)}
    [data-topology-photo], [data-topology-photo] .equipment-schematic {
      width: ${TOPOLOGY_PHOTO_WIDTH}px !important; height: ${height}px !important;
      margin: 0 !important; border: 0 !important; border-radius: 0 !important;
      background: #f6f8fb !important; box-shadow: none !important;
    }
    [data-topology-photo] .reference-grid-canvas {
      width: ${TOPOLOGY_PHOTO_WIDTH}px !important; margin: 0 !important;
      background: #f6f8fb !important; background-image: none !important;
    }
    [data-topology-photo] *, [data-topology-photo] *::before, [data-topology-photo] *::after {
      animation: none !important; transition: none !important;
    }`;
  container.prepend(style);
  const xhtml = new XMLSerializer().serializeToString(container);
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${TOPOLOGY_PHOTO_WIDTH}" height="${height}"><foreignObject width="100%" height="100%">${xhtml}</foreignObject></svg>`;
  const image = new view.Image();
  image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  await image.decode();
  const canvas = root.createElement("canvas");
  canvas.width = TOPOLOGY_PHOTO_WIDTH * PHOTO_PIXEL_SCALE;
  canvas.height = Math.ceil(height * PHOTO_PIXEL_SCALE);
  const context = canvas.getContext("2d");
  if (!context) throw new Error("\u5F53\u524D\u6D4F\u89C8\u5668\u4E0D\u652F\u6301 PNG \u6444\u5F71");
  context.fillStyle = "#f6f8fb";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) => canvas.toBlob((blob) => {
    if (blob) resolve(blob);
    else reject(new Error("PNG \u751F\u6210\u5931\u8D25\uFF0C\u8BF7\u91CD\u8BD5"));
  }, "image/png"));
}
function downloadPhotography(root, blob, name) {
  const url = URL.createObjectURL(blob);
  const anchor = root.createElement("a");
  anchor.href = url;
  anchor.download = name;
  root.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), DOWNLOAD_URL_LIFETIME_MS);
}
function photographySourceName(source) {
  return source.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_").replace(/[. ]+$/g, "").slice(0, 80) || "\u62D3\u6251\u56DE\u653E";
}
function mountTopologyPhotography(root, createSession, pausePlayback, getTimeRange) {
  const button = root.getElementById("visualPhotographyButton");
  const menu = root.getElementById("visualPhotographyMenu");
  const currentButton = root.getElementById("visualPhotographyCurrent");
  const sequenceButton = root.getElementById("visualPhotographySequence");
  const status = root.getElementById("visualPhotographyStatus");
  const cancelButton = root.getElementById("visualPhotographyCancel");
  const startInput = root.getElementById("visualPhotographyStartTime");
  const countInput = root.getElementById("visualPhotographyCount");
  if (!button) return {
    setAvailable() {
    },
    cancel() {
    },
    destroy() {
    }
  };
  const controls = new AbortController();
  let task = null;
  let available = false;
  let startTimeEdited = false;
  const updateControls = () => {
    if (button) button.disabled = !available || Boolean(task);
    if (currentButton) currentButton.disabled = !available || Boolean(task);
    if (sequenceButton) sequenceButton.disabled = !available || Boolean(task);
    if (cancelButton) cancelButton.hidden = !task;
  };
  const showMenu = (open) => {
    if (menu) menu.hidden = !open;
    button?.setAttribute("aria-expanded", String(open));
  };
  const report = (message, error = false) => {
    if (!status) return;
    status.textContent = message;
    status.dataset.error = String(error);
  };
  const photograph = async (sequence) => {
    if (task || !available) return;
    const bounds = getTimeRange();
    const startTime = sequence ? startInput?.valueAsNumber : void 0;
    const photoLimit = sequence ? countInput?.valueAsNumber : 1;
    if (sequence && (!Number.isFinite(startTime) || startTime < 0 || startTime > bounds.endTime)) {
      report(`\u8D77\u59CB\u65F6\u95F4\u987B\u5728 0 \u81F3 ${bounds.endTime} \u79D2\u4E4B\u95F4`, true);
      startInput?.focus();
      return;
    }
    if (!Number.isInteger(photoLimit) || photoLimit < 1 || photoLimit > MAX_TOPOLOGY_PHOTOGRAPHS) {
      report(`\u62CD\u6444\u5F20\u6570\u987B\u4E3A 1 \u81F3 ${MAX_TOPOLOGY_PHOTOGRAPHS} \u7684\u6574\u6570`, true);
      countInput?.focus();
      return;
    }
    pausePlayback();
    const session = createSession(startTime);
    if (!session) return;
    showMenu(false);
    const activeTask = new AbortController();
    task = activeTask;
    updateControls();
    try {
      const styles = topologyPhotographyStyles(root);
      const times = sequence ? session.times : session.times.slice(0, 1);
      const photos = [];
      let signature = null;
      let totalBytes = 0;
      for (let index = 0; index < times.length; index += 1) {
        await new Promise((resolve) => setTimeout(resolve, 0));
        activeTask.signal.throwIfAborted();
        const snapshot = session.snapshotAt(times[index]);
        const nextSignature = waferPositionSignature(snapshot);
        report(`\u6B63\u5728\u62CD\u6444\uFF1A${photos.length} \u5F20 \xB7 ${index + 1}/${times.length}`);
        if (index > 0 && nextSignature === signature) continue;
        const markup = index === 0 ? session.currentMarkup : session.renderSnapshot(snapshot);
        const photo = await captureTopologyPng(root, markup, styles);
        activeTask.signal.throwIfAborted();
        totalBytes += photo.size;
        if (totalBytes > MAX_PHOTOGRAPHY_BYTES) {
          throw new Error("\u7167\u7247\u603B\u91CF\u8D85\u8FC7 512 MB\uFF0C\u8BF7\u5C06\u65F6\u95F4\u8F74\u79FB\u5230\u9760\u540E\u4F4D\u7F6E\u5206\u6BB5\u62CD\u6444");
        }
        photos.push({ name: photographyFileName(photos.length + 1, times[index]), data: photo });
        signature = nextSignature;
        if (photos.length >= photoLimit) break;
      }
      activeTask.signal.throwIfAborted();
      const source = photographySourceName(session.sourceName);
      if (sequence) {
        report(`\u6B63\u5728\u6253\u5305 ${photos.length} \u5F20\u7167\u7247\u2026`);
        const archive = await createPhotographyArchive(photos, activeTask.signal);
        activeTask.signal.throwIfAborted();
        downloadPhotography(root, archive, `${source}-\u8FDE\u7EED\u62CD\u7167.zip`);
      } else {
        downloadPhotography(root, photos[0].data, `${source}-${photos[0].name}`);
      }
      report(sequence ? `\u5DF2\u4E0B\u8F7D ${photos.length} \u5F20\u7167\u7247` : "\u5DF2\u4E0B\u8F7D\u5F53\u524D\u7167\u7247");
    } catch (error) {
      if (activeTask.signal.aborted) report("\u62CD\u6444\u5DF2\u53D6\u6D88");
      else report(error instanceof Error ? error.message : String(error), true);
    } finally {
      if (task === activeTask) task = null;
      updateControls();
    }
  };
  button?.addEventListener("click", () => {
    const bounds = getTimeRange();
    if (startInput) {
      startInput.max = String(bounds.endTime);
      if (!startTimeEdited) startInput.value = String(bounds.currentTime);
    }
    showMenu(Boolean(menu?.hidden));
    if (menu && !menu.hidden) currentButton?.focus();
  }, { signal: controls.signal });
  startInput?.addEventListener("input", () => {
    startTimeEdited = true;
  }, { signal: controls.signal });
  currentButton?.addEventListener("click", () => void photograph(false), { signal: controls.signal });
  sequenceButton?.addEventListener("click", () => void photograph(true), { signal: controls.signal });
  cancelButton?.addEventListener("click", () => task?.abort(), { signal: controls.signal });
  root.addEventListener("click", (event) => {
    if (!event.target.closest(".topology-photography")) showMenu(false);
  }, { signal: controls.signal });
  root.addEventListener("focusin", (event) => {
    if (!event.target.closest(".topology-photography")) showMenu(false);
  }, { signal: controls.signal });
  root.addEventListener("keydown", (event) => {
    if (menu?.hidden || !root.activeElement?.closest(".topology-photography")) return;
    if (event.key === "Escape") {
      showMenu(false);
      button?.focus();
    }
  }, { signal: controls.signal });
  updateControls();
  return {
    setAvailable(value) {
      available = value;
      if (!value) startTimeEdited = false;
      updateControls();
    },
    cancel() {
      task?.abort();
      showMenu(false);
    },
    destroy() {
      task?.abort();
      controls.abort();
      showMenu(false);
    }
  };
}

// src/group_analysis_view.ts
function resourceCapacityDetail(item) {
  const metric = item.resourceCapacity;
  if (!metric) return "\u5C1A\u672A\u8BA1\u7B97\u8D44\u6E90\u4E0A\u754C";
  return [
    metric.detail,
    metric.upperBoundWph != null ? `\u8D44\u6E90\u4E0A\u754C ${metric.upperBoundWph.toFixed(1)} \u7247/h` : "",
    metric.limitingResources?.length ? `\u9650\u5236\u8D44\u6E90\uFF1A${metric.limitingResources.join("\u3001")}` : "",
    metric.relaxations?.length ? `\u653E\u677E\u6761\u4EF6\uFF1A${metric.relaxations.join("\uFF1B")}` : ""
  ].filter(Boolean).join("\uFF1B");
}
function escapeHtml(value) {
  return String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}
function finiteText(value, digits, suffix = "") {
  return value === null || !Number.isFinite(value) ? "\u2014" : `${value.toFixed(digits)}${suffix}`;
}
function percentText(value, fromRatio = false) {
  const normalized = value === null ? null : value * (fromRatio ? 100 : 1);
  return finiteText(normalized, 2, "%");
}
function durationText(value) {
  if (value === null || !Number.isFinite(value)) return "\u2014";
  return value >= 1e3 ? `${(value / 1e3).toFixed(2)} s` : `${value.toFixed(1)} ms`;
}
function csvNumber(value, digits) {
  return value === null || !Number.isFinite(value) ? "\u2014" : value.toFixed(digits);
}
function csvPercent(value, fromRatio = false) {
  const normalized = value === null ? null : value * (fromRatio ? 100 : 1);
  return csvNumber(normalized, 2);
}
function caseLabel(item, index) {
  return item.name || `t${index + 1}`;
}
function csvEscape(value) {
  return /[",\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}
var DEFAULT_SELECTED_METRIC_IDS = [
  "throughput",
  "average_recompute_time",
  "company_capacity_baseline",
  "company_capacity_ratio",
  "bottleneck_candidates",
  "makespan",
  "validation",
  "cpu_time",
  "departure_interval_cv",
  "process_chamber_dwell",
  "robot_wafer_dwell",
  "system_residence",
  "system_residence_cv"
];
function selectedMetricIds(summary) {
  return new Set(summary.selectedMetricIds ?? DEFAULT_SELECTED_METRIC_IDS);
}
function validationText(item) {
  if (item.analysisStatus && item.analysisStatus !== "completed") {
    return item.error || item.analysisStatus || "\u2014";
  }
  return item.validationPassed ? "\u901A\u8FC7" : item.validation || item.status || "\u2014";
}
var CSV_COLUMNS = [
  { metricId: "throughput", header: "\u4EA7\u80FD\uFF08\u7247/\u5C0F\u65F6\uFF09", value: (item) => csvNumber(item.throughputPerHour, 1) },
  { metricId: "average_recompute_time", header: "\u5E73\u5747\u91CD\u7B97\u65F6\u95F4\uFF08ms\uFF09", value: (item) => csvNumber(item.averageRecomputeTimeMs ?? null, 1) },
  { metricId: "company_capacity_baseline", header: "\u4EA7\u80FD\u57FA\u7EBF\uFF08\u7247/\u5C0F\u65F6\uFF09", value: (item) => csvNumber(item.companyCapacityBaselineWph ?? null, 1) },
  { metricId: "company_capacity_ratio", header: "\u4EA7\u80FD\u6BD4", value: (item) => csvNumber(item.companyCapacityRatio ?? null, 2) },
  { metricId: "resource_capacity_upper_bound", header: "\u8D44\u6E90\u4EA7\u80FD\u4E0A\u754C\uFF08\u7247/\u5C0F\u65F6\uFF09", value: (item) => csvNumber(item.resourceCapacity?.upperBoundWph ?? null, 1) },
  { metricId: "resource_capacity_attainment", header: "\u8D44\u6E90\u4E0A\u754C\u8FBE\u6210\u7387\uFF08%\uFF09", value: (item) => csvPercent(item.resourceCapacity?.attainmentRatio ?? null, true) },
  { metricId: "bottleneck_candidates", header: "\u74F6\u9888\u5229\u7528\u7387\uFF08%\uFF09", value: (item) => csvPercent(item.bottleneckUtilization, true) },
  { metricId: "makespan", header: "Makespan\uFF08s\uFF09", value: (item) => csvNumber(item.makespan, 2) },
  { metricId: "validation", header: "\u6821\u9A8C\u7ED3\u679C", value: validationText },
  { metricId: "cpu_time", header: "\u7B97\u6CD5\u603B\u8017\u65F6\uFF08ms\uFF09", value: (item) => csvNumber(item.cpuTimeMs, 1) },
  { metricId: "departure_interval_cv", header: "\u51FA\u7AD9 CV", value: (item) => csvNumber(item.departureIntervalCv, 2) },
  { metricId: "process_chamber_dwell", header: "\u52A0\u5DE5\u8154\u9A7B\u7559\u5747\u503C\uFF08s\uFF09", value: (item) => csvNumber(item.processChamberDwellMeanSeconds, 2) },
  { metricId: "robot_wafer_dwell", header: "\u673A\u5668\u624B\u9A7B\u7559\u5747\u503C\uFF08s\uFF09", value: (item) => csvNumber(item.robotWaferDwellMeanSeconds, 2) },
  { metricId: "system_residence", header: "\u7CFB\u7EDF\u505C\u7559\u5747\u503C\uFF08s\uFF09", value: (item) => csvNumber(item.waferSystemResidenceMeanSeconds, 2) },
  { metricId: "system_residence_cv", header: "\u7CFB\u7EDF\u505C\u7559 CV", value: (item) => csvNumber(item.waferSystemResidenceCv, 2) },
  { metricId: "loadlock_wafers_per_cycle", header: "LoadLock \u6BCF\u5468\u671F\u6676\u5706\uFF08\u7247\uFF09", value: (item) => csvNumber(item.loadLockWafersPerCycle, 2) },
  { metricId: "loadlock_full_cycle_ratio", header: "LoadLock \u6EE1\u8F7D\u5468\u671F\u7387\uFF08%\uFF09", value: (item) => csvPercent(item.loadLockFullCycleRatio, true) },
  { metricId: "loadlock_empty_cycle_ratio", header: "LoadLock \u7A7A\u8F7D\u5468\u671F\u7387\uFF08%\uFF09", value: (item) => csvPercent(item.loadLockEmptyCycleRatio, true) }
];
function testGroupSummaryCsv(summary) {
  const selected = selectedMetricIds(summary);
  const columns = CSV_COLUMNS.filter((column) => selected.has(column.metricId));
  const headers = ["\u6D4B\u8BD5", ...columns.map((column) => column.header)];
  const rows = summary.cases.map((item, index) => [
    caseLabel(item, index),
    ...columns.map((column) => column.value(item, summary))
  ].map(csvEscape));
  return [headers.map(csvEscape).join(","), ...rows.map((row) => row.join(","))].join("\r\n");
}
function resultTable(summary, selected) {
  return summary.cases.map((item, index) => {
    const cells = [`<th scope="row">${escapeHtml(caseLabel(item, index))}</th>`];
    if (selected.has("throughput")) cells.push(`<td>${finiteText(item.throughputPerHour, 1, " \u7247/h")}</td>`);
    if (selected.has("average_recompute_time")) cells.push(`<td>${durationText(item.averageRecomputeTimeMs ?? null)}</td>`);
    if (selected.has("company_capacity_baseline")) cells.push(`<td>${finiteText(item.companyCapacityBaselineWph ?? null, 1, " \u7247/h")}</td>`);
    if (selected.has("company_capacity_ratio")) {
      const ratio = item.companyCapacityRatio ?? null;
      cells.push(`<td class="${(ratio ?? 1) < 1 ? "loss" : "gain"}">${finiteText(ratio, 2)}</td>`);
    }
    if (selected.has("resource_capacity_upper_bound")) cells.push(`<td title="${escapeHtml(resourceCapacityDetail(item))}">${finiteText(item.resourceCapacity?.upperBoundWph ?? null, 1, " \u7247/h")}</td>`);
    if (selected.has("resource_capacity_attainment")) cells.push(`<td title="${escapeHtml(resourceCapacityDetail(item))}">${percentText(item.resourceCapacity?.attainmentRatio ?? null, true)}${item.resourceCapacity?.status === "window-exceeds-bound" ? " \xB7 \u7A97\u53E3\u8D85\u754C" : ""}</td>`);
    if (selected.has("bottleneck_candidates")) cells.push(`<td>${percentText(item.bottleneckUtilization, true)}</td>`);
    if (selected.has("makespan")) cells.push(`<td>${finiteText(item.makespan, 2, " s")}</td>`);
    if (selected.has("validation")) cells.push(`<td>${item.analysisStatus && item.analysisStatus !== "completed" ? `<span class="group-fail">${escapeHtml(item.error || item.analysisStatus)}</span>` : item.validationPassed ? '<span class="group-pass">\u901A\u8FC7</span>' : `<span class="group-fail">${escapeHtml(item.validation || item.status)}</span>`}</td>`);
    if (selected.has("cpu_time")) cells.push(`<td>${durationText(item.cpuTimeMs)}</td>`);
    if (selected.has("departure_interval_cv")) cells.push(`<td>${finiteText(item.departureIntervalCv, 2)}</td>`);
    if (selected.has("process_chamber_dwell")) cells.push(`<td>${finiteText(item.processChamberDwellMeanSeconds, 2, " s")}</td>`);
    if (selected.has("robot_wafer_dwell")) cells.push(`<td>${finiteText(item.robotWaferDwellMeanSeconds, 2, " s")}</td>`);
    if (selected.has("system_residence")) cells.push(`<td>${finiteText(item.waferSystemResidenceMeanSeconds, 2, " s")}</td>`);
    if (selected.has("system_residence_cv")) cells.push(`<td>${finiteText(item.waferSystemResidenceCv, 2)}</td>`);
    if (selected.has("loadlock_wafers_per_cycle")) cells.push(`<td>${finiteText(item.loadLockWafersPerCycle, 2, " \u7247")}</td>`);
    if (selected.has("loadlock_full_cycle_ratio")) cells.push(`<td>${percentText(item.loadLockFullCycleRatio, true)}</td>`);
    if (selected.has("loadlock_empty_cycle_ratio")) cells.push(`<td>${percentText(item.loadLockEmptyCycleRatio, true)}</td>`);
    const rowClasses = [
      item.analysisStatus && item.analysisStatus !== "completed" ? "is-incomplete" : ""
    ].filter(Boolean).join(" ");
    const columns = CSV_COLUMNS.filter((column) => selected.has(column.metricId));
    const sortable = cells.map((cell, i) => i ? cell.replace("<td", `<td data-sort-value="${escapeHtml(columns[i - 1].value(item, summary))}"`) : cell);
    return `<tr${rowClasses ? ` class="${rowClasses}"` : ""}>${sortable.join("")}</tr>`;
  }).join("");
}
function renderTestGroupAnalysis(summary, groupName) {
  const selected = selectedMetricIds(summary);
  selected.add("throughput");
  selected.add("average_recompute_time");
  const tableHeaders = ["<th>\u6D4B\u8BD5</th>"];
  if (selected.has("throughput")) tableHeaders.push("<th>\u4EA7\u80FD</th>");
  if (selected.has("average_recompute_time")) tableHeaders.push("<th>\u5E73\u5747\u91CD\u7B97\u65F6\u95F4</th>");
  if (selected.has("company_capacity_baseline")) tableHeaders.push("<th>\u4EA7\u80FD\u57FA\u7EBF</th>");
  if (selected.has("company_capacity_ratio")) tableHeaders.push("<th>\u4EA7\u80FD\u6BD4</th>");
  if (selected.has("resource_capacity_upper_bound")) tableHeaders.push("<th>\u8D44\u6E90\u4EA7\u80FD\u4E0A\u754C</th>");
  if (selected.has("resource_capacity_attainment")) tableHeaders.push("<th>\u8D44\u6E90\u4E0A\u754C\u8FBE\u6210\u7387</th>");
  if (selected.has("bottleneck_candidates")) tableHeaders.push("<th>\u74F6\u9888\u5229\u7528\u7387</th>");
  if (selected.has("makespan")) tableHeaders.push("<th>Makespan</th>");
  if (selected.has("validation")) tableHeaders.push("<th>\u6821\u9A8C\u7ED3\u679C</th>");
  if (selected.has("cpu_time")) tableHeaders.push("<th>\u7B97\u6CD5\u603B\u8017\u65F6</th>");
  if (selected.has("departure_interval_cv")) tableHeaders.push("<th>\u51FA\u7AD9 CV</th>");
  if (selected.has("process_chamber_dwell")) tableHeaders.push("<th>\u52A0\u5DE5\u8154\u9A7B\u7559\u5747\u503C</th>");
  if (selected.has("robot_wafer_dwell")) tableHeaders.push("<th>\u673A\u5668\u624B\u9A7B\u7559\u5747\u503C</th>");
  if (selected.has("system_residence")) tableHeaders.push("<th>\u7CFB\u7EDF\u505C\u7559\u5747\u503C</th>");
  if (selected.has("system_residence_cv")) tableHeaders.push("<th>\u7CFB\u7EDF\u505C\u7559 CV</th>");
  if (selected.has("loadlock_wafers_per_cycle")) tableHeaders.push("<th>LoadLock \u6BCF\u5468\u671F\u6676\u5706</th>");
  if (selected.has("loadlock_full_cycle_ratio")) tableHeaders.push("<th>LoadLock \u6EE1\u8F7D\u5468\u671F\u7387</th>");
  if (selected.has("loadlock_empty_cycle_ratio")) tableHeaders.push("<th>LoadLock \u7A7A\u8F7D\u5468\u671F\u7387</th>");
  return `
    <div class="group-analysis-actions">
      <button class="btn small" type="button" data-return-run-results>\u2190 \u8FD4\u56DE\u8FD0\u884C\u7ED3\u679C</button>
      <button class="btn small" type="button" data-reconfigure-analysis>\u91CD\u65B0\u9009\u62E9\u6307\u6807\u4E0E\u6D4B\u8BD5</button>
      <button type="button" class="btn small" data-group-export-csv>\u5BFC\u51FA CSV</button>
    </div>
    ${summary.timedOut ? '<p class="group-analysis-warning">\u5DF2\u8FBE\u5230\u65F6\u95F4\u9884\u7B97\uFF0C\u62A5\u544A\u4FDD\u7559\u5DF2\u5B8C\u6210\u7684\u90E8\u5206\u3002</p>' : ""}
    <div class="table-responsive group-analysis-table-scroll" tabindex="0" role="region" aria-label="\u9010\u6D4B\u8BD5\u5206\u6790\u62A5\u544A\uFF0C\u53EF\u6A2A\u5411\u6EDA\u52A8">
        <table class="table-custom group-analysis-table">
          <caption class="sr-only">${escapeHtml(groupName || "\u5F53\u524D\u6D4B\u8BD5\u7EC4")}\u9010\u6D4B\u8BD5\u6307\u6807</caption>
          <thead><tr>${tableHeaders.map((header, index) => index === 0 ? header.replace("<th>", '<th scope="col">') : header.replace("<th>", `<th scope="col" aria-sort="none"><button type="button" data-analysis-sort="${index}">`).replace("</th>", " \u2195</button></th>")).join("")}</tr></thead>
          <tbody>${resultTable(summary, selected)}</tbody>
        </table>
    </div>`;
}

// src/workspace_visualizer.ts
var ALL_ACTION_DIAGNOSTIC_STATUSES = [
  "enabled",
  "physical-blocked",
  "deadlock-blocked"
];
var PICK_MOVE_TYPES2 = /* @__PURE__ */ new Set([0, 2]);
var PLACE_MOVE_TYPES = /* @__PURE__ */ new Set([1, 3]);
var SWAP_MOVE2 = 4;
var DECISION_COMPLETION_MOVE_TYPES = /* @__PURE__ */ new Set([...PLACE_MOVE_TYPES, SWAP_MOVE2]);
var PRIMITIVE_DECISION_COMPLETION_MOVE_TYPES = /* @__PURE__ */ new Set([
  ...PICK_MOVE_TYPES2,
  ...PLACE_MOVE_TYPES,
  SWAP_MOVE2
]);
var PRE_TRANS_MOVE2 = 5;
var PREPARE_MOVE = 6;
var COMPLETE_MOVE = 7;
var PROCESS_MOVE = 9;
var PRE_PREPARE_MOVE = 10;
var PUMP_MOVE = 12;
var VENT_MOVE = 13;
var CLEAN_MOVE = 14;
var LOADLOCK_ENVIRONMENT_MOVE_TYPES = /* @__PURE__ */ new Set([PRE_PREPARE_MOVE, PUMP_MOVE, VENT_MOVE]);
var PLAYBACK_FRAME_INTERVAL_MS = 40;
var DEFAULT_PLAYBACK_SPEED = 4;
var PERFORMANCE_DISPLAY_TOLERANCE = 1e-6;
var DEFAULT_LOAD_PORT_CAPACITY = 25;
var ACTIVITY_CATEGORIES = [
  "process",
  "clean",
  "door",
  "transfer",
  "environment",
  "other"
];
var ACTIVITY_CATEGORY_LABELS = {
  process: "\u52A0\u5DE5",
  clean: "\u6E05\u6D01",
  door: "\u5F00\u5173\u95E8",
  transfer: "\u53D6\u653E / \u642C\u8FD0",
  environment: "\u62BD\u5145\u6C14",
  other: "\u5176\u4ED6"
};
var MOVE_NAMES2 = {
  0: "\u53D6\u7247",
  1: "\u653E\u7247",
  2: "\u591A\u7247\u53D6\u7247",
  3: "\u591A\u7247\u653E\u7247",
  4: "\u6362\u7247",
  5: "\u673A\u68B0\u624B\u8F6C\u4F4D",
  6: "\u5F00\u95E8",
  7: "\u5173\u95E8",
  8: "\u540E\u7F6E\u5B8C\u6210",
  9: "\u52A0\u5DE5",
  10: "\u73AF\u5883\u5207\u6362",
  11: "\u5BF9\u51C6",
  12: "\u62BD\u771F\u7A7A",
  13: "\u5145\u6C14",
  14: "\u6E05\u6D01"
};
var STATUS_LABELS2 = {
  idle: "\u7A7A\u95F2",
  occupied: "\u5DF2\u8F7D\u7247",
  door: "\u95E8\u52A8\u4F5C",
  transfer: "\u4F20\u8F93\u4E2D",
  processing: "\u52A0\u5DE5\u4E2D",
  cleaning: "\u6E05\u6D01\u4E2D",
  environment: "\u73AF\u5883\u5207\u6362"
};
var DOOR_LABELS = {
  closed: "\u95E8\u5DF2\u5173\u95ED",
  opening: "\u6B63\u5728\u5F00\u95E8",
  open: "\u95E8\u5DF2\u6253\u5F00",
  closing: "\u6B63\u5728\u5173\u95E8",
  doorless: "\u65E0\u95E8\u7ED3\u6784"
};
function finiteNumber3(value, fallback = 0) {
  const number = Number(value);
  return Number.isFinite(number) ? number : fallback;
}
function nullableFiniteNumber(value) {
  if (value === null || value === void 0 || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}
function listValue(value) {
  return Array.isArray(value) ? value : [];
}
function normalizeMovePayload(payload) {
  const records = Array.isArray(payload) ? payload : payload && typeof payload === "object" && Array.isArray(payload.MoveList) ? payload.MoveList : null;
  if (!records) throw new Error("\u6587\u4EF6\u5FC5\u987B\u662F MoveList \u6570\u7EC4\uFF0C\u6216\u5305\u542B MoveList \u5B57\u6BB5\u7684 JSON \u5BF9\u8C61");
  return records.filter((record3) => Boolean(record3) && typeof record3 === "object" && !Array.isArray(record3)).map((record3) => ({ ...record3 }));
}
function normalizeReplayLogPayload(payload) {
  const logEntries = Array.isArray(payload) ? payload : null;
  const reconstruction = logEntries ? reconstructExecutionLog(logEntries) : null;
  if (!reconstruction) {
    throw new Error("\u6587\u4EF6\u5FC5\u987B\u662F\u5305\u542B AlgOutput \u7684\u5E73\u53F0\u590D\u73B0\u65E5\u5FD7\uFF0C\u666E\u901A MoveList \u6587\u4EF6\u4E0D\u53D7\u652F\u6301");
  }
  const moves = reconstruction.records.map((record3) => {
    const actualStart = record3.actualStart ?? record3.planStart;
    const actualEnd = record3.actualEnd ?? (record3.actualStart === null ? record3.planEnd : actualStart + Math.max(0, record3.planEnd - record3.planStart));
    return {
      ...record3.raw,
      PlannedStartTime: record3.planStart,
      PlannedEndTime: record3.planEnd,
      StartTime: actualStart,
      EndTime: actualEnd
    };
  });
  const entries = logEntries.filter((entry) => Boolean(entry) && typeof entry === "object" && !Array.isArray(entry));
  const scheduleUpdates = entries.filter((entry) => entry.Describe === "AlgSchedule").map((entry) => entry.Info).filter((info) => Boolean(info) && typeof info === "object" && !Array.isArray(info));
  const topologyInfo = entries.filter((entry) => entry.Describe === "AlgInit" || entry.Describe === "AlgSchedule").map((entry) => entry.Info).find((info) => Boolean(info) && typeof info === "object" && !Array.isArray(info) && Boolean(info.Stations) && Boolean(info.Robots));
  const device = topologyInfo ? {
    Stations: structuredClone(topologyInfo.Stations),
    Robots: structuredClone(topologyInfo.Robots)
  } : null;
  return {
    moves,
    device,
    ...replayLogContext(entries, topologyInfo),
    loadPortReplenishments: normalizeLoadPortReplenishments({
      ReplayContext: { updates: scheduleUpdates }
    })
  };
}
function normalizeDecisionCandidate(candidate, actor = "") {
  return {
    actionId: String(candidate.actionId ?? ""),
    actor: String(candidate.actor ?? actor),
    kind: String(candidate.kind ?? ""),
    flowKind: String(candidate.flowKind ?? candidate.kind ?? ""),
    robot: String(candidate.robot ?? ""),
    materialIds: listValue(candidate.materialIds).map(String),
    waferId: finiteNumber3(candidate.waferId),
    stageIndex: finiteNumber3(candidate.stageIndex),
    source: String(candidate.source ?? ""),
    sourceSlot: finiteNumber3(candidate.sourceSlot),
    destination: String(candidate.destination ?? ""),
    destinationSlot: finiteNumber3(candidate.destinationSlot),
    earliestStart: finiteNumber3(candidate.earliestStart),
    finishTime: finiteNumber3(candidate.finishTime),
    rank: finiteNumber3(candidate.rank),
    selected: Boolean(candidate.selected),
    executed: Boolean(candidate.executed),
    priorityDeferred: Boolean(candidate.priorityDeferred),
    policyScore: finiteNumber3(candidate.policyScore),
    policyPreference: Math.max(0, Math.min(1, finiteNumber3(candidate.policyPreference))),
    expectedRemainingMakespan: nullableFiniteNumber(candidate.expectedRemainingMakespan),
    expectedRemainingCost: nullableFiniteNumber(candidate.expectedRemainingCost),
    medianRemainingMakespan: nullableFiniteNumber(candidate.medianRemainingMakespan),
    lowerRemainingMakespan: nullableFiniteNumber(candidate.lowerRemainingMakespan),
    upperRemainingMakespan: nullableFiniteNumber(candidate.upperRemainingMakespan),
    makespanDelta: nullableFiniteNumber(candidate.makespanDelta)
  };
}
function normalizeReplayActionDiagnostic(value) {
  const kind = String(value.kind ?? "").toLowerCase();
  const status = String(value.status ?? "").toLowerCase();
  if (!["pick", "place", "swap"].includes(kind)) return null;
  if (!["enabled", "physical-blocked", "deadlock-blocked"].includes(status)) return null;
  return {
    actionId: String(value.actionId ?? ""),
    kind,
    status,
    reason: String(value.reason ?? ""),
    actor: String(value.actor ?? ""),
    robot: String(value.robot ?? ""),
    materialIds: listValue(value.materialIds).map(String),
    source: String(value.source ?? ""),
    sourceSlot: finiteNumber3(value.sourceSlot),
    destination: String(value.destination ?? ""),
    destinationSlot: finiteNumber3(value.destinationSlot),
    duplicateCount: Math.max(0, Math.round(finiteNumber3(value.duplicateCount))),
    earliestStart: finiteNumber3(value.earliestStart),
    finishTime: finiteNumber3(value.finishTime)
  };
}
function normalizeDecisionTrace(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return [];
  const record3 = payload;
  const rawTrace = record3.DecisionTrace;
  if (!Array.isArray(rawTrace)) return [];
  const traceMeta = record3.DecisionTraceMeta;
  const meta = traceMeta && typeof traceMeta === "object" && !Array.isArray(traceMeta) ? traceMeta : {};
  return rawTrace.filter((step) => Boolean(step) && typeof step === "object" && !Array.isArray(step)).map((step) => {
    const model = "actions";
    const rawCandidates = Array.isArray(step.candidates) ? step.candidates : [];
    let candidates = rawCandidates.filter((candidate) => Boolean(candidate) && typeof candidate === "object" && !Array.isArray(candidate)).map((candidate) => normalizeDecisionCandidate(candidate)).sort((left, right) => left.rank - right.rank || right.policyPreference - left.policyPreference);
    const rawGroups = Array.isArray(step.candidateGroups) ? step.candidateGroups : [];
    let candidateGroups = rawGroups.filter((group) => Boolean(group) && typeof group === "object" && !Array.isArray(group)).map((group) => {
      const actor = String(group.actor ?? "");
      const groupCandidates = listValue(group.candidates).filter((candidate) => Boolean(candidate) && typeof candidate === "object" && !Array.isArray(candidate)).map((candidate) => normalizeDecisionCandidate(candidate, actor)).sort((left, right) => left.rank - right.rank || right.policyPreference - left.policyPreference).map((candidate, index, rows) => ({
        ...candidate,
        rank: candidate.rank || index + 1,
        policyPreference: rows.length === 1 && candidate.policyPreference === 0 ? 1 : candidate.policyPreference
      }));
      return {
        actor,
        label: String(group.label ?? (actor === "atmosphere" ? "\u5927\u6C14\u7AEF Actor" : "\u771F\u7A7A\u7AEF Actor")),
        selectedActionId: String(group.selectedActionId ?? ""),
        executedActionId: String(group.executedActionId ?? ""),
        candidateCount: Math.max(groupCandidates.length, finiteNumber3(group.candidateCount, groupCandidates.length)),
        shownCandidateCount: Math.max(groupCandidates.length, finiteNumber3(group.shownCandidateCount, groupCandidates.length)),
        candidatesTruncated: Boolean(group.candidatesTruncated),
        candidates: groupCandidates
      };
    });
    if (candidateGroups.length) candidates = candidateGroups.flatMap((group) => group.candidates);
    const actionDiagnostics = listValue(step.actionDiagnostics).filter((action) => Boolean(action) && typeof action === "object" && !Array.isArray(action)).map(normalizeReplayActionDiagnostic).filter((action) => Boolean(action));
    const rawActionCounts = step.actionCounts && typeof step.actionCounts === "object" ? step.actionCounts : {};
    return {
      model,
      modelLabel: String(step.modelLabel ?? meta.model ?? "\u52A8\u4F5C\u8BCA\u65AD"),
      decisionIndex: finiteNumber3(step.decisionIndex),
      time: finiteNumber3(step.time),
      revision: finiteNumber3(step.revision),
      roundIndex: finiteNumber3(step.roundIndex),
      roundKind: String(step.roundKind ?? ""),
      selectedActionId: String(step.selectedActionId ?? ""),
      executedActionId: String(step.executedActionId ?? ""),
      candidateCount: Math.max(candidates.length, finiteNumber3(step.candidateCount, candidates.length)),
      shownCandidateCount: Math.max(candidates.length, finiteNumber3(step.shownCandidateCount, candidates.length)),
      candidatesTruncated: Boolean(step.candidatesTruncated),
      modelEvaluated: Boolean(step.modelEvaluated),
      replayEvaluated: Boolean(step.replayEvaluated),
      candidates,
      candidateGroups,
      actionDiagnosticsSource: String(step.actionDiagnosticsSource ?? ""),
      actionDiagnosticsProvider: String(step.actionDiagnosticsProvider ?? ""),
      actionCounts: {
        enabled: finiteNumber3(rawActionCounts.enabled),
        "physical-blocked": finiteNumber3(rawActionCounts["physical-blocked"]),
        "deadlock-blocked": finiteNumber3(rawActionCounts["deadlock-blocked"])
      },
      actionDiagnostics
    };
  }).sort((left, right) => left.time - right.time || left.decisionIndex - right.decisionIndex);
}
function decisionAtTime(trace, time) {
  let selected = null;
  for (const step of trace) {
    if (step.time > time + PERFORMANCE_DISPLAY_TOLERANCE) break;
    selected = step;
  }
  return selected ?? trace[0] ?? null;
}
function naturalCompare(left, right) {
  return left.localeCompare(right, void 0, { numeric: true, sensitivity: "base" });
}
function escapeHtml2(value) {
  return String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}
function formatSeconds(value) {
  return Number.isFinite(value) ? value.toFixed(1) : "0.0";
}
function materialIds(move, field = "MatIDList") {
  return listValue(move[field]).map(String).filter(Boolean);
}
function normalizeLoadPortReplenishments(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return [];
  const replayContext = payload.ReplayContext;
  if (!replayContext || typeof replayContext !== "object" || Array.isArray(replayContext)) return [];
  const updates = listValue(replayContext.updates).filter((update) => Boolean(update) && typeof update === "object" && !Array.isArray(update)).sort((left, right) => finiteNumber3(left.CurrentTime) - finiteNumber3(right.CurrentTime));
  const knownTaskIdsByPort = /* @__PURE__ */ new Map();
  const replenishments = [];
  updates.forEach((update, updateIndex) => {
    const materials = listValue(update.Materials).filter((material) => Boolean(material) && typeof material === "object" && !Array.isArray(material));
    const currentByPortAndTask = /* @__PURE__ */ new Map();
    for (const material of materials) {
      const port = String(material.SrcPortName ?? "").trim();
      const currentModule = String(material.CurrentModuleName ?? "").trim();
      const taskId = String(material.TaskID ?? "").trim();
      const wafer = String(material.ID ?? material.Name ?? "").trim();
      const slot = Math.trunc(finiteNumber3(material.SlotID));
      if (!port || currentModule !== port || !taskId || !wafer || slot < 1) continue;
      const byTask = currentByPortAndTask.get(port) ?? /* @__PURE__ */ new Map();
      const taskMaterials = byTask.get(taskId) ?? [];
      taskMaterials.push({ wafer, slot, taskId });
      byTask.set(taskId, taskMaterials);
      currentByPortAndTask.set(port, byTask);
    }
    for (const [port, byTask] of currentByPortAndTask) {
      const knownTaskIds = knownTaskIdsByPort.get(port) ?? /* @__PURE__ */ new Set();
      for (const [taskId, taskMaterials] of byTask) {
        if (updateIndex > 0 && !knownTaskIds.has(taskId)) {
          replenishments.push({
            time: finiteNumber3(update.CurrentTime),
            moduleName: port,
            materials: taskMaterials.sort((left, right) => left.slot - right.slot)
          });
        }
        knownTaskIds.add(taskId);
      }
      knownTaskIdsByPort.set(port, knownTaskIds);
    }
  });
  return replenishments;
}
function materialInstanceId(move, material, index) {
  const taskIds = listValue(move.TaskID).map(String).filter(Boolean);
  const taskId = taskIds[index] ?? taskIds[0] ?? "";
  if (taskId) return `${material}\0${taskId}`;
  const processJobs = listValue(move.PJobName).map(String).filter(Boolean);
  const processJob = processJobs[index] ?? processJobs[0] ?? "";
  return processJob ? `${material}\0${processJob}` : material;
}
function isCleaningMove(move) {
  if (move.MoveType === CLEAN_MOVE) return true;
  if (move.MoveType !== PROCESS_MOVE) return false;
  const materialList = move.MatIDList;
  const explicitlyEmpty = Array.isArray(materialList) && materialList.length === 0;
  if (String(move.CleanTaskName ?? "").trim()) return true;
  if (Object.prototype.hasOwnProperty.call(move, "CleanTaskName")) return explicitlyEmpty;
  return explicitlyEmpty || Boolean(String(move.CleanRecipe ?? "").trim());
}
function firstStation(move, field) {
  return String(listValue(move[field])[0] ?? "");
}
function isRobotName(name, configuredRobotNames) {
  return Boolean(configuredRobotNames?.has(name)) || /^(ATR|VTR|ATM|VTM|VAC|TM\d*|ROBOT)/i.test(name);
}
function robotEnvironment(name, definition = {}) {
  const type = String(definition.Type ?? "");
  if (/ATM|ATR|大气/i.test(type) || /^(ATR|ATM)/i.test(name)) return "atmosphere";
  return "vacuum";
}
function robotCapacity(definition, holdingCount = 0) {
  const declaredCapacity = finiteNumber3(definition.Capacity, 0);
  const armSlotCount = Object.values(definition.ArmInfo ?? {}).reduce((maximum, arm) => {
    if (!arm || typeof arm !== "object") return maximum;
    return Math.max(maximum, listValue(arm.SlotIDs).length);
  }, 0);
  return Math.max(1, declaredCapacity, armSlotCount, holdingCount);
}
function isDummyPortName(name) {
  return /DUMMY/i.test(name) && /PORT/i.test(name);
}
function splitWaferOrigin(origin) {
  const trimmed = origin.trim();
  const separator = trimmed.lastIndexOf(".");
  if (separator <= 0 || separator === trimmed.length - 1) {
    return { moduleName: trimmed, slotLabel: "" };
  }
  return {
    moduleName: trimmed.slice(0, separator),
    slotLabel: trimmed.slice(separator + 1)
  };
}
function isDummyWaferOrigin(origin) {
  const { moduleName } = splitWaferOrigin(origin);
  return Boolean(moduleName) && isDummyPortName(moduleName);
}
var DUMMY_MATERIAL_ID_START2 = 1e5;
function isDummyWafer(wafer, origin) {
  if (isDummyWaferOrigin(origin)) return true;
  const materialId = Number(wafer);
  return Number.isInteger(materialId) && materialId >= DUMMY_MATERIAL_ID_START2;
}
function waferSurfaceLabel(wafer, origin) {
  if (isDummyWafer(wafer, origin) && wafer) return wafer;
  if (!origin) return "\u6765\u6E90\u672A\u77E5";
  return origin;
}
function isBufferModule(name, type = "") {
  return type.trim().toLowerCase() === "buffer" || /^BUF(?:FER)?(?:[_-]?\w+)?$/i.test(name.trim());
}
function isCoolerModule(name, type = "") {
  return type.trim().toLowerCase() === "cooler" || /^(CL|COOL(?:ER)?)$/i.test(name.trim());
}
function isAlignerModule(name, type = "") {
  return type.trim().toLowerCase() === "aligner" || /^(AL|ALIGNER)$/i.test(name.trim());
}
function isHeaterModule(name, type = "") {
  return type.trim().toLowerCase() === "heater" || /^HEATER$/i.test(name.trim());
}
function isTopologyHiddenModule(module2) {
  const name = module2.name.trim();
  const type = module2.type.trim().toLowerCase();
  return isBufferModule(name, type) || /^LP4$/i.test(name);
}
function isLoadPortName(name, type = "") {
  const normalizedType = type.trim().toLowerCase();
  return normalizedType === "loadport" || normalizedType === "dummyport" || isDummyPortName(name) || /^(LP\d*|P\d+|.*PORT)$/i.test(name);
}
function isLoadLockName(name, type = "") {
  return !isBufferModule(name, type) && (type.toLowerCase() === "loadlock" || /^LL?[A-Z]$/i.test(name));
}
function initialLoadLockEnvironment(device, name) {
  const lastItem = String(device?.Stations?.[name]?.LastItem ?? "");
  if (/VTR|VAC|真空/i.test(lastItem)) return "\u771F\u7A7A";
  if (/ATR|ATM|大气/i.test(lastItem)) return "\u5927\u6C14";
  return "\u5927\u6C14";
}
function isDoorlessModule(name, type = "") {
  return isCoolerModule(name, type) || isBufferModule(name, type);
}
function isProcessModule(name, type = "") {
  const normalizedType = type.toLowerCase();
  return /process|chamber/.test(normalizedType) || /^(PM|CH)\w*/i.test(name);
}
function normalizeMoves(moves) {
  return moves.map((move, index) => {
    const startTime = finiteNumber3(move.StartTime);
    const endTime = Math.max(startTime, finiteNumber3(move.EndTime, startTime));
    return {
      ...move,
      MoveID: finiteNumber3(move.MoveID, index + 1),
      MoveType: finiteNumber3(move.MoveType, -1),
      ModuleName: String(move.ModuleName ?? ""),
      StartTime: startTime,
      EndTime: endTime
    };
  }).sort((left, right) => left.StartTime - right.StartTime || left.EndTime - right.EndTime || left.MoveID - right.MoveID);
}
function collectModuleDefinitions(moves, device, configuredRobotNames = /* @__PURE__ */ new Set()) {
  const modules = /* @__PURE__ */ new Map();
  const stationDefinitions = device?.Stations ?? {};
  const hasConfiguredStations = Object.keys(stationDefinitions).length > 0;
  for (const move of moves) {
    const candidates = [
      move.ModuleName,
      ...listValue(move.SrcStationList),
      ...listValue(move.DestStationList),
      ...listValue(move.StationList)
    ].map(String).filter(Boolean);
    for (const name of candidates) {
      if (hasConfiguredStations && !stationDefinitions[name]) continue;
      if (!isRobotName(name, configuredRobotNames) && !modules.has(name)) {
        modules.set(name, { type: String(stationDefinitions[name]?.Type ?? "") });
      }
    }
  }
  return modules;
}
function collectRobotNames(moves, device) {
  const configuredRobotNames = new Set(Object.keys(device?.Robots ?? {}));
  const names = new Set(configuredRobotNames);
  for (const move of moves) {
    if (isRobotName(move.ModuleName, configuredRobotNames)) names.add(move.ModuleName);
    const robot = String(move.Robot ?? "");
    if (robot) names.add(robot);
  }
  return [...names].sort(naturalCompare);
}
function initialMaterialLocations(moves) {
  const locations = /* @__PURE__ */ new Map();
  for (const move of moves) {
    if (move.MoveType === SWAP_MOVE2) {
      const station2 = String(listValue(move.StationList)[0] ?? "");
      for (const material of materialIds(move, "RecvMatList")) {
        if (!locations.has(material)) locations.set(material, station2);
      }
      for (const material of materialIds(move, "SendMatList")) {
        if (!locations.has(material)) locations.set(material, move.ModuleName);
      }
      continue;
    }
    const fallback = PICK_MOVE_TYPES2.has(move.MoveType) ? firstStation(move, "SrcStationList") : PLACE_MOVE_TYPES.has(move.MoveType) ? move.ModuleName : move.MoveType === PROCESS_MOVE ? move.ModuleName : "";
    for (const material of materialIds(move)) {
      if (!locations.has(material) && fallback) locations.set(material, fallback);
    }
  }
  return locations;
}
function initialMaterialOrigins(moves) {
  const origins = /* @__PURE__ */ new Map();
  const setOrigin = (material, module2, slot = 0) => {
    if (!material || !module2 || origins.has(material)) return;
    origins.set(material, slot > 0 ? `${module2}.${slot}` : module2);
  };
  for (const move of moves) {
    if (move.MoveType === SWAP_MOVE2) {
      materialIds(move, "RecvMatList").forEach((material, index) => {
        setOrigin(
          material,
          indexedStation(move, "StationList", index),
          indexedSlot(move, "StnSendSlotList", index)
        );
      });
      for (const material of materialIds(move, "SendMatList")) {
        setOrigin(material, move.ModuleName);
      }
      continue;
    }
    const source = PICK_MOVE_TYPES2.has(move.MoveType) ? "SrcStationList" : "";
    const fallback = source ? "" : PLACE_MOVE_TYPES.has(move.MoveType) || move.MoveType === PROCESS_MOVE ? move.ModuleName : "";
    materialIds(move).forEach((material, index) => {
      setOrigin(
        material,
        source ? indexedStation(move, source, index) : fallback,
        source ? indexedSlot(move, "SrcSlotList", index) : 0
      );
    });
  }
  return origins;
}
function applyCompletedTransfer(move, locations) {
  if (PICK_MOVE_TYPES2.has(move.MoveType)) {
    for (const material of materialIds(move)) locations.set(material, move.ModuleName);
    return;
  }
  if (PLACE_MOVE_TYPES.has(move.MoveType)) {
    const destination = firstStation(move, "DestStationList");
    if (destination) {
      for (const material of materialIds(move)) locations.set(material, destination);
    }
    return;
  }
  if (move.MoveType === SWAP_MOVE2) {
    const station2 = String(listValue(move.StationList)[0] ?? "");
    for (const material of materialIds(move, "RecvMatList")) locations.set(material, move.ModuleName);
    for (const material of materialIds(move, "SendMatList")) locations.set(material, station2);
  }
}
function indexedStation(move, field, index) {
  const stations = listValue(move[field]).map(String);
  return String(stations[index] ?? stations[0] ?? "");
}
function indexedSlot(move, field, index) {
  const slots = listValue(move[field]);
  const slot = finiteNumber3(slots[index] ?? slots[0], 0);
  return Number.isInteger(slot) && slot > 0 ? slot : 0;
}
function loadPortCapacity(device, name, observedMaximum) {
  const definition = device?.Stations?.[name] ?? {};
  const declaredSlots = listValue(definition.Slots).map((value) => finiteNumber3(value, 0));
  const declaredCapacity = Math.max(
    finiteNumber3(definition.Capacity, 0),
    declaredSlots.length,
    ...declaredSlots
  );
  return Math.max(
    1,
    declaredCapacity || DEFAULT_LOAD_PORT_CAPACITY,
    observedMaximum
  );
}
function stationSlotCapacity(device, name, defaultCapacity = 1) {
  const definition = device?.Stations?.[name] ?? {};
  const declaredSlots = listValue(definition.Slots).map((value) => finiteNumber3(value, 0));
  return Math.max(
    1,
    defaultCapacity,
    finiteNumber3(definition.Capacity, 0),
    declaredSlots.length,
    ...declaredSlots
  );
}
function buildLoadPortSlots(records, device, time, initialLocations, processedMaterials, replenishments) {
  const names = /* @__PURE__ */ new Set();
  for (const [name, definition] of Object.entries(device?.Stations ?? {})) {
    if (isLoadPortName(name, String(definition?.Type ?? ""))) names.add(name);
  }
  for (const location of initialLocations.values()) {
    if (isLoadPortName(location, String(device?.Stations?.[location]?.Type ?? ""))) names.add(location);
  }
  const observedMaximum = /* @__PURE__ */ new Map();
  for (const move of records) {
    if (!PICK_MOVE_TYPES2.has(move.MoveType)) continue;
    materialIds(move).forEach((material, index) => {
      const source = indexedStation(move, "SrcStationList", index);
      const type = String(device?.Stations?.[source]?.Type ?? "");
      if (!source || !isLoadPortName(source, type)) return;
      names.add(source);
      const slot = indexedSlot(move, "SrcSlotList", index);
      if (!slot) return;
      observedMaximum.set(source, Math.max(observedMaximum.get(source) ?? 0, slot));
    });
  }
  const result = /* @__PURE__ */ new Map();
  for (const name of names) {
    const slotMaterialHistory = /* @__PURE__ */ new Map();
    const generationSlots = /* @__PURE__ */ new Map();
    const generationStartTimes = /* @__PURE__ */ new Map([[0, 0]]);
    const materialGenerations = /* @__PURE__ */ new Map();
    for (const move of records) {
      if (!PICK_MOVE_TYPES2.has(move.MoveType)) continue;
      materialIds(move).forEach((material, index) => {
        if (indexedStation(move, "SrcStationList", index) !== name) return;
        const slot = indexedSlot(move, "SrcSlotList", index);
        if (!slot) return;
        const instanceId = materialInstanceId(move, material, index);
        const history = slotMaterialHistory.get(slot) ?? [];
        let generation = history.indexOf(instanceId);
        if (generation < 0) {
          generation = history.length;
          history.push(instanceId);
          slotMaterialHistory.set(slot, history);
        }
        const slots = generationSlots.get(generation) ?? /* @__PURE__ */ new Map();
        if (!slots.has(slot)) slots.set(slot, { wafer: material, instanceId });
        generationSlots.set(generation, slots);
        materialGenerations.set(instanceId, generation);
        if (generation > 0) {
          generationStartTimes.set(
            generation,
            Math.min(generationStartTimes.get(generation) ?? Number.POSITIVE_INFINITY, move.StartTime)
          );
        }
      });
    }
    for (const replenishment of replenishments.filter((item) => item.moduleName === name)) {
      const generations = replenishment.materials.map((material) => materialGenerations.get(`${material.wafer}\0${material.taskId}`) ?? materialGenerations.get(material.wafer) ?? [...materialGenerations.entries()].find(([instanceId]) => instanceId === material.wafer || instanceId.startsWith(`${material.wafer}\0`))?.[1]).filter((generation2) => generation2 !== void 0);
      const generation = generations.length ? Math.max(...generations) : Math.max(...generationSlots.keys(), -1) + 1;
      const replenishedSlots = generationSlots.get(generation) ?? /* @__PURE__ */ new Map();
      for (const material of replenishment.materials) {
        const declaredInstanceId = `${material.wafer}\0${material.taskId}`;
        const instanceId = materialGenerations.has(declaredInstanceId) ? declaredInstanceId : [...materialGenerations.keys()].find((candidate) => candidate === material.wafer || candidate.startsWith(`${material.wafer}\0`)) ?? declaredInstanceId;
        replenishedSlots.set(material.slot, { wafer: material.wafer, instanceId });
        materialGenerations.set(instanceId, generation);
        observedMaximum.set(name, Math.max(observedMaximum.get(name) ?? 0, material.slot));
      }
      generationSlots.set(generation, replenishedSlots);
      generationStartTimes.set(
        generation,
        Math.min(generationStartTimes.get(generation) ?? Number.POSITIVE_INFINITY, replenishment.time)
      );
    }
    const activeGeneration = [...generationSlots.keys()].filter((generation) => generation === 0 || (generationStartTimes.get(generation) ?? Number.POSITIVE_INFINITY) <= time).reduce((latest, generation) => Math.max(latest, generation), 0);
    const occupancy = new Map(generationSlots.get(activeGeneration) ?? []);
    if (!occupancy.size && !generationSlots.size) {
      const legacyInitialMaterials = [...initialLocations.entries()].filter(([, location]) => location === name).map(([material]) => material).sort(naturalCompare);
      legacyInitialMaterials.forEach((material, index) => occupancy.set(index + 1, { wafer: material, instanceId: material }));
    }
    for (const move of records) {
      const materials = materialIds(move);
      if (PICK_MOVE_TYPES2.has(move.MoveType)) {
        if (move.EndTime > time) continue;
        materials.forEach((material, index) => {
          if (indexedStation(move, "SrcStationList", index) !== name) return;
          const instanceId = materialInstanceId(move, material, index);
          if ((materialGenerations.get(instanceId) ?? 0) !== activeGeneration) return;
          const slot = indexedSlot(move, "SrcSlotList", index);
          if (slot) occupancy.delete(slot);
          else {
            const current = [...occupancy.entries()].find(([, wafer]) => wafer.instanceId === instanceId);
            if (current) occupancy.delete(current[0]);
          }
        });
      } else if (PLACE_MOVE_TYPES.has(move.MoveType) && move.EndTime <= time) {
        materials.forEach((material, index) => {
          if (indexedStation(move, "DestStationList", index) !== name) return;
          const instanceId = materialInstanceId(move, material, index);
          if ((materialGenerations.get(instanceId) ?? 0) !== activeGeneration) return;
          let slot = indexedSlot(move, "DestSlotList", index);
          if (!slot) {
            slot = 1;
            while (occupancy.has(slot)) slot += 1;
          }
          occupancy.set(slot, { wafer: material, instanceId });
          observedMaximum.set(name, Math.max(observedMaximum.get(name) ?? 0, slot));
        });
      }
    }
    const occupiedMaximum = occupancy.size ? Math.max(...occupancy.keys()) : 0;
    const capacity = loadPortCapacity(
      device,
      name,
      Math.max(observedMaximum.get(name) ?? 0, occupiedMaximum, occupancy.size)
    );
    result.set(name, Array.from({ length: capacity }, (_, index) => {
      const occupied = occupancy.get(index + 1);
      return {
        slot: index + 1,
        wafer: occupied?.wafer ?? "",
        processed: Boolean(occupied && processedMaterials.has(occupied.instanceId))
      };
    }));
  }
  return result;
}
function buildReplayStationSlots(records, device, time, initialLocations, processedMaterials, currentMaterialInstances) {
  const isSlottedStation = (name, type) => isLoadLockName(name, type) || type.toLowerCase() === "multiprocesschamber";
  const names = /* @__PURE__ */ new Set();
  for (const [name, definition] of Object.entries(device?.Stations ?? {})) {
    if (isSlottedStation(name, String(definition?.Type ?? ""))) names.add(name);
  }
  for (const location of initialLocations.values()) {
    if (isSlottedStation(location, String(device?.Stations?.[location]?.Type ?? ""))) names.add(location);
  }
  const initialByStation = /* @__PURE__ */ new Map();
  const observedMaximum = /* @__PURE__ */ new Map();
  const occupyInitial = (station2, slot, material) => {
    if (!station2 || !slot || !material || initialLocations.get(material) !== station2) return;
    names.add(station2);
    const occupancy = initialByStation.get(station2) ?? /* @__PURE__ */ new Map();
    if (!occupancy.has(slot)) occupancy.set(slot, material);
    initialByStation.set(station2, occupancy);
    observedMaximum.set(station2, Math.max(observedMaximum.get(station2) ?? 0, slot));
  };
  for (const move of records) {
    if (PICK_MOVE_TYPES2.has(move.MoveType)) {
      materialIds(move).forEach((material, index) => {
        const source = indexedStation(move, "SrcStationList", index);
        if (!isSlottedStation(source, String(device?.Stations?.[source]?.Type ?? ""))) return;
        occupyInitial(source, indexedSlot(move, "SrcSlotList", index), material);
      });
    } else if (move.MoveType === SWAP_MOVE2) {
      materialIds(move, "RecvMatList").forEach((material, index) => {
        const station2 = indexedStation(move, "StationList", index);
        if (!isSlottedStation(station2, String(device?.Stations?.[station2]?.Type ?? ""))) return;
        occupyInitial(station2, indexedSlot(move, "StnSendSlotList", index), material);
      });
    }
  }
  const result = /* @__PURE__ */ new Map();
  for (const name of names) {
    const occupancy = new Map(initialByStation.get(name) ?? []);
    const initialMaterials = [...initialLocations.entries()].filter(([, location]) => location === name).map(([material]) => material).sort(naturalCompare);
    const assigned = new Set(occupancy.values());
    let fallbackSlot = 1;
    for (const material of initialMaterials) {
      if (assigned.has(material)) continue;
      while (occupancy.has(fallbackSlot)) fallbackSlot += 1;
      occupancy.set(fallbackSlot, material);
      assigned.add(material);
    }
    for (const move of records) {
      if (move.EndTime > time) continue;
      const materials = materialIds(move);
      if (PICK_MOVE_TYPES2.has(move.MoveType)) {
        materials.forEach((material, index) => {
          if (indexedStation(move, "SrcStationList", index) !== name) return;
          const slot = indexedSlot(move, "SrcSlotList", index);
          if (slot) occupancy.delete(slot);
          else {
            const current = [...occupancy.entries()].find(([, wafer]) => wafer === material);
            if (current) occupancy.delete(current[0]);
          }
        });
      } else if (PLACE_MOVE_TYPES.has(move.MoveType)) {
        materials.forEach((material, index) => {
          if (indexedStation(move, "DestStationList", index) !== name) return;
          let slot = indexedSlot(move, "DestSlotList", index);
          if (!slot) {
            slot = 1;
            while (occupancy.has(slot)) slot += 1;
          }
          occupancy.set(slot, material);
          observedMaximum.set(name, Math.max(observedMaximum.get(name) ?? 0, slot));
        });
      } else if (move.MoveType === SWAP_MOVE2) {
        materialIds(move, "RecvMatList").forEach((material, index) => {
          if (indexedStation(move, "StationList", index) !== name) return;
          const slot = indexedSlot(move, "StnSendSlotList", index);
          if (slot) occupancy.delete(slot);
          else {
            const current = [...occupancy.entries()].find(([, wafer]) => wafer === material);
            if (current) occupancy.delete(current[0]);
          }
        });
        materialIds(move, "SendMatList").forEach((material, index) => {
          if (indexedStation(move, "StationList", index) !== name) return;
          let slot = indexedSlot(move, "StnRecvSlotList", index);
          if (!slot) {
            slot = 1;
            while (occupancy.has(slot)) slot += 1;
          }
          occupancy.set(slot, material);
          observedMaximum.set(name, Math.max(observedMaximum.get(name) ?? 0, slot));
        });
      }
    }
    const occupiedMaximum = occupancy.size ? Math.max(...occupancy.keys()) : 0;
    const capacity = loadPortCapacity(
      device,
      name,
      Math.max(observedMaximum.get(name) ?? 0, occupiedMaximum, initialMaterials.length)
    );
    result.set(name, Array.from({ length: capacity }, (_, index) => {
      const wafer = occupancy.get(index + 1) ?? "";
      const instanceId = currentMaterialInstances.get(wafer) ?? wafer;
      return { slot: index + 1, wafer, processed: Boolean(wafer && processedMaterials.has(instanceId)) };
    }));
  }
  return result;
}
function moveProgress(move, time) {
  const duration = move.EndTime - move.StartTime;
  if (duration <= 0) return time >= move.EndTime ? 1 : 0;
  return Math.max(0, Math.min(1, (time - move.StartTime) / duration));
}
function activeTarget(move) {
  return firstStation(move, "DestStationList") || firstStation(move, "SrcStationList") || String(listValue(move.StationList)[0] ?? "") || (!isRobotName(move.ModuleName) ? move.ModuleName : "");
}
function buildWorkspaceSnapshot(moves, device, requestedTime, replenishments = []) {
  const records = normalizeMoves(moves);
  const endTime = records.reduce((maximum, move) => Math.max(maximum, move.EndTime), 0);
  const normalizedRequestedTime = requestedTime === Number.POSITIVE_INFINITY ? endTime : finiteNumber3(requestedTime);
  const time = Math.max(0, Math.min(normalizedRequestedTime, endTime));
  const robotNames = collectRobotNames(records, device);
  const robotNameSet = new Set(robotNames);
  const definitions = collectModuleDefinitions(records, device, robotNameSet);
  const initialLocations = initialMaterialLocations(records);
  const waferOrigins = initialMaterialOrigins(records);
  const locations = new Map(initialLocations);
  const doorStates = /* @__PURE__ */ new Map();
  const loadLockDoors = projectLoadLockDoors(records, device, time, [...definitions].filter(([name, definition]) => isLoadLockName(name, definition.type)).map(([name]) => name));
  const environments = /* @__PURE__ */ new Map();
  const requiredProcesses = /* @__PURE__ */ new Map();
  for (const move of records) {
    if (move.MoveType !== PROCESS_MOVE) continue;
    materialIds(move).forEach((material, index) => {
      const instanceId = materialInstanceId(move, material, index);
      requiredProcesses.set(instanceId, (requiredProcesses.get(instanceId) ?? 0) + 1);
    });
  }
  const completedProcesses = /* @__PURE__ */ new Map();
  const processedMaterials = /* @__PURE__ */ new Set();
  const currentMaterialInstances = /* @__PURE__ */ new Map();
  for (const move of records) {
    materialIds(move).forEach((material, index) => {
      if (!currentMaterialInstances.has(material)) {
        currentMaterialInstances.set(material, materialInstanceId(move, material, index));
      }
    });
  }
  const activeMoves = [];
  let completedMoves = 0;
  for (const [name, definition] of definitions) {
    doorStates.set(name, isDoorlessModule(name, definition.type) ? "doorless" : "closed");
    if (isLoadLockName(name, definition.type)) {
      environments.set(name, initialLoadLockEnvironment(device, name));
    }
  }
  for (const move of records) {
    const active = move.StartTime <= time && time < move.EndTime;
    const completed = move.EndTime <= time;
    if (move.StartTime <= time) {
      materialIds(move).forEach((material, index) => {
        currentMaterialInstances.set(material, materialInstanceId(move, material, index));
      });
    }
    if (active) activeMoves.push(move);
    if (completed) {
      completedMoves += 1;
      applyCompletedTransfer(move, locations);
      if (move.MoveType === PROCESS_MOVE) {
        materialIds(move).forEach((material, index) => {
          const instanceId = materialInstanceId(move, material, index);
          const completed2 = (completedProcesses.get(instanceId) ?? 0) + 1;
          completedProcesses.set(instanceId, completed2);
          if (completed2 >= (requiredProcesses.get(instanceId) ?? 1)) {
            processedMaterials.add(instanceId);
          }
        });
      }
    }
    const doorVisualActive = move.StartTime <= time && time < move.EndTime;
    if (move.MoveType === PREPARE_MOVE) {
      if (doorVisualActive) doorStates.set(move.ModuleName, "opening");
      else if (completed) doorStates.set(move.ModuleName, "open");
    } else if (move.MoveType === COMPLETE_MOVE) {
      if (doorVisualActive) doorStates.set(move.ModuleName, "closing");
      else if (completed) doorStates.set(move.ModuleName, "closed");
    } else if (LOADLOCK_ENVIRONMENT_MOVE_TYPES.has(move.MoveType) && (active || completed)) {
      const currentState = move.MoveType === PUMP_MOVE ? "VAC" : move.MoveType === VENT_MOVE ? "ATM" : String(move.CurState ?? "");
      const environment = /VTR|VAC/i.test(currentState) ? "\u771F\u7A7A" : /ATR|ATM/i.test(currentState) ? "\u5927\u6C14" : currentState;
      if (environment) environments.set(move.ModuleName, active ? `${environment}\u5207\u6362\u4E2D` : environment);
    }
  }
  for (const replenishment of replenishments) {
    if (replenishment.time > time) continue;
    for (const material of replenishment.materials) {
      currentMaterialInstances.set(material.wafer, `${material.wafer}\0${material.taskId}`);
    }
  }
  const isProcessed = (material) => processedMaterials.has(
    currentMaterialInstances.get(material) ?? material
  );
  const robotTargets = /* @__PURE__ */ new Map();
  for (const move of activeMoves) {
    if (isRobotName(move.ModuleName, robotNameSet)) robotTargets.set(move.ModuleName, activeTarget(move));
  }
  const lastRobotTargets = /* @__PURE__ */ new Map();
  for (const move of records) {
    if (move.StartTime > time || !isRobotName(move.ModuleName, robotNameSet)) continue;
    const target = activeTarget(move);
    if (target) lastRobotTargets.set(move.ModuleName, target);
  }
  const wafersByLocation = /* @__PURE__ */ new Map();
  for (const [material, location] of locations) {
    if (!location) continue;
    const wafers = wafersByLocation.get(location) ?? [];
    wafers.push(material);
    wafersByLocation.set(location, wafers);
  }
  for (const wafers of wafersByLocation.values()) wafers.sort(naturalCompare);
  const loadPortSlots = buildLoadPortSlots(
    records,
    device,
    time,
    initialLocations,
    processedMaterials,
    replenishments
  );
  const stationSlotSnapshots = buildReplayStationSlots(
    records,
    device,
    time,
    initialLocations,
    processedMaterials,
    currentMaterialInstances
  );
  const modules = [...definitions.entries()].map(([name, definition]) => {
    const moduleMoves = activeMoves.filter((move) => move.ModuleName === name || firstStation(move, "SrcStationList") === name || firstStation(move, "DestStationList") === name || listValue(move.StationList).map(String).includes(name));
    const primaryMove = moduleMoves.find(isCleaningMove) ?? moduleMoves.find((move) => move.MoveType === PROCESS_MOVE) ?? moduleMoves.find((move) => LOADLOCK_ENVIRONMENT_MOVE_TYPES.has(move.MoveType)) ?? moduleMoves.find((move) => [PREPARE_MOVE, COMPLETE_MOVE].includes(move.MoveType)) ?? moduleMoves[0];
    let status = (wafersByLocation.get(name)?.length ?? 0) > 0 ? "occupied" : "idle";
    if (primaryMove && isCleaningMove(primaryMove)) status = "cleaning";
    else if (primaryMove?.MoveType === PROCESS_MOVE) status = "processing";
    else if (primaryMove && LOADLOCK_ENVIRONMENT_MOVE_TYPES.has(primaryMove.MoveType)) status = "environment";
    else if (primaryMove && [PREPARE_MOVE, COMPLETE_MOVE].includes(primaryMove.MoveType)) status = "door";
    else if (primaryMove) status = "transfer";
    const currentEnvironment = String(primaryMove?.CurState ?? "");
    const prePrepareType = String(primaryMove?.PrePrepareType ?? "");
    const loadLockPhase = primaryMove && LOADLOCK_ENVIRONMENT_MOVE_TYPES.has(primaryMove.MoveType) ? primaryMove.MoveType === PUMP_MOVE || /VTR|VAC|PUMP/i.test(`${currentEnvironment} ${prePrepareType}`) ? "pumping" : primaryMove.MoveType === VENT_MOVE || /ATR|ATM|VENT/i.test(`${currentEnvironment} ${prePrepareType}`) ? "venting" : "" : "";
    return {
      name,
      type: definition.type,
      status,
      door: doorStates.get(name) ?? "closed",
      loadLockDoors: loadLockDoors.get(name),
      wafers: wafersByLocation.get(name) ?? [],
      processedWafers: (wafersByLocation.get(name) ?? []).filter(isProcessed),
      loadPortSlots: loadPortSlots.get(name) ?? [],
      loadLockSlots: isLoadLockName(name, definition.type) ? stationSlotSnapshots.get(name) ?? [] : [],
      processSlots: definition.type.toLowerCase() === "multiprocesschamber" ? stationSlotSnapshots.get(name) : void 0,
      slotCapacity: stationSlotCapacity(device, name, isCoolerModule(name, definition.type) ? 3 : 1),
      activeMoveName: primaryMove ? isCleaningMove(primaryMove) ? "\u6E05\u6D01" : MOVE_NAMES2[primaryMove.MoveType] ?? `\u52A8\u4F5C ${primaryMove.MoveType}` : "",
      progress: primaryMove ? moveProgress(primaryMove, time) : 0,
      environment: environments.get(name) ?? "",
      loadLockPhase,
      isRobotTarget: [...robotTargets.values()].includes(name)
    };
  }).sort((left, right) => naturalCompare(left.name, right.name));
  const robots = robotNames.map((name) => {
    const move = activeMoves.find((record3) => record3.ModuleName === name);
    const definition = device?.Robots?.[name] ?? {};
    const wafers = wafersByLocation.get(name) ?? [];
    return {
      name,
      type: String(definition.Type ?? ""),
      capacity: robotCapacity(definition, wafers.length),
      arms: configuredRobotArms(definition),
      slotWafers: robotSlotWafers(records, time, name, wafers),
      environment: robotEnvironment(name, definition),
      railMotion: robotEnvironment(name, definition) === "atmosphere" ? atmosphereRailMotion(records, name, time) : void 0,
      wafers,
      processedWafers: wafers.filter(isProcessed),
      busy: Boolean(move),
      source: move ? firstStation(move, "SrcStationList") : "",
      target: robotTargets.get(name) ?? lastRobotTargets.get(name) ?? "",
      activeMoveName: move ? MOVE_NAMES2[move.MoveType] ?? `\u52A8\u4F5C ${move.MoveType}` : "",
      isPreTrans: move?.MoveType === PRE_TRANS_MOVE2,
      preTransProgress: move?.MoveType === PRE_TRANS_MOVE2 ? moveProgress(move, time) : 1
    };
  });
  return {
    time,
    endTime,
    completedMoves,
    topologyLayout: device ? detectDeviceTopologyLayout(device) : void 0,
    totalMoves: records.length,
    activeMoves,
    modules,
    robots,
    waferOrigins: Object.fromEntries(waferOrigins),
    waferCount: new Set(records.flatMap((move) => materialIds(move))).size
  };
}
function stationCapacity(device, name) {
  const definition = device?.Stations?.[name] ?? {};
  const slots = listValue(definition.Slots).map((value) => finiteNumber3(value, 0)).filter((value) => Number.isInteger(value) && value > 0);
  return Math.max(1, finiteNumber3(definition.Capacity, 0), slots.length);
}
function routeByPJobName(plan, pjobName) {
  const routes = Array.isArray(plan?.routes) ? plan.routes : [];
  const routeByName = new Map(routes.filter((route) => route && typeof route === "object" && !Array.isArray(route)).map((route) => [String(route.name ?? ""), route]));
  const aliases = /* @__PURE__ */ new Map();
  const rounds = Array.isArray(plan?.rounds) ? plan.rounds : [];
  rounds.forEach((round, roundIndex) => {
    const cjobs = Array.isArray(round?.cjobs) ? round.cjobs : [];
    cjobs.forEach((cjob, cjobIndex) => {
      const row = cjob;
      const cjobName = String(row.key ?? `C${cjobIndex + 1}`);
      const pjobs = Array.isArray(row.pjobs) ? row.pjobs : [];
      pjobs.forEach((pjob, pjobIndex) => {
        const job = pjob;
        const shortName = String(job.jobName ?? `P${pjobIndex + 1}`);
        const route = routeByName.get(String(job.routeRef ?? ""));
        if (!route) return;
        aliases.set(`${roundIndex + 1}.${cjobName}.${shortName}`, route);
        if (!aliases.has(shortName)) aliases.set(shortName, route);
      });
    });
  });
  return aliases.get(pjobName) ?? aliases.get(pjobName.split(".").at(-1) ?? "") ?? null;
}
function replayMaterialProgress(records) {
  const progress = /* @__PURE__ */ new Map();
  const update = (move, materials, stepField, pjobOffset = 0) => {
    const stepIds = listValue(move[stepField]);
    const pjobs = listValue(move.PJobName);
    materials.forEach((material, index) => {
      const previous = progress.get(material) ?? { pjobName: "", stepId: "", explicitTargets: [] };
      const explicitTarget = indexedStation(move, "DestStationList", index);
      progress.set(material, {
        pjobName: String(pjobs[pjobOffset + index] ?? pjobs[index] ?? previous.pjobName),
        stepId: String(stepIds[index] ?? previous.stepId),
        explicitTargets: explicitTarget ? [explicitTarget] : []
      });
    });
  };
  for (const move of [...records].sort((left, right) => left.EndTime - right.EndTime || left.MoveID - right.MoveID)) {
    if (move.MoveType === SWAP_MOVE2) {
      const received = materialIds(move, "RecvMatList");
      update(move, received, "RecvMatStepIDList");
      update(move, materialIds(move, "SendMatList"), "SendMatStepIDList", received.length);
    } else {
      update(move, materialIds(move), "StepIDList");
    }
  }
  return progress;
}
function nextRouteResources(plan, progress) {
  if (!progress) return [];
  if (progress.explicitTargets.length) return progress.explicitTargets;
  const route = routeByPJobName(plan, progress.pjobName);
  const stages = Array.isArray(route?.stages) ? route.stages : [];
  const currentIndex = stages.findIndex((stage) => String(stage.stepId ?? "") === progress.stepId);
  if (currentIndex < 0) return [];
  const postStepIds = listValue(stages[currentIndex].postStepIds).map(String);
  const nextStages = postStepIds.length ? stages.filter((stage) => postStepIds.includes(String(stage.stepId ?? ""))) : stages.slice(currentIndex + 1, currentIndex + 2);
  return [...new Set(nextStages.flatMap((stage) => Array.isArray(stage.visits) ? stage.visits.map((visit) => String(visit.stationName ?? "")) : []).filter(Boolean))];
}
function hasConsistentTransferReplay(records, device) {
  const locations = initialMaterialLocations(records);
  const robotNames = new Set(Object.keys(device.Robots ?? {}));
  const locationCount = (location) => [...locations.values()].filter((current) => current === location).length;
  const orderedTransfers = records.filter((move) => PICK_MOVE_TYPES2.has(move.MoveType) || PLACE_MOVE_TYPES.has(move.MoveType) || move.MoveType === SWAP_MOVE2).sort((left, right) => left.EndTime - right.EndTime || left.MoveID - right.MoveID);
  for (const move of orderedTransfers) {
    if (PICK_MOVE_TYPES2.has(move.MoveType)) {
      const materials = materialIds(move);
      for (let index = 0; index < materials.length; index += 1) {
        const material = materials[index];
        const source = indexedStation(move, "SrcStationList", index);
        if (!source || locations.get(material) !== source) return false;
        const robotDefinition = device.Robots?.[move.ModuleName] ?? {};
        if (!robotNames.has(move.ModuleName) || locationCount(move.ModuleName) >= robotCapacity(robotDefinition)) return false;
        locations.set(material, move.ModuleName);
      }
      continue;
    }
    if (PLACE_MOVE_TYPES.has(move.MoveType)) {
      const materials = materialIds(move);
      for (let index = 0; index < materials.length; index += 1) {
        const material = materials[index];
        const destination = indexedStation(move, "DestStationList", index);
        if (!destination || locations.get(material) !== move.ModuleName) return false;
        if (locationCount(destination) >= stationCapacity(device, destination)) return false;
        locations.set(material, destination);
      }
      continue;
    }
    const received = materialIds(move, "RecvMatList");
    const sent = materialIds(move, "SendMatList");
    for (let index = 0; index < received.length; index += 1) {
      const station2 = indexedStation(move, "StationList", index);
      if (!station2 || locations.get(received[index]) !== station2) return false;
      locations.set(received[index], move.ModuleName);
    }
    for (let index = 0; index < sent.length; index += 1) {
      const station2 = indexedStation(move, "StationList", index);
      if (!station2 || locations.get(sent[index]) !== move.ModuleName) return false;
      if (locationCount(station2) >= stationCapacity(device, station2)) return false;
      locations.set(sent[index], station2);
    }
  }
  return true;
}
function detectTerminalPlaybackDeadlock(moves, device, plan) {
  if (!moves.length || !device || !plan) return null;
  const records = normalizeMoves(moves);
  if (!hasConsistentTransferReplay(records, device)) return null;
  const snapshot = buildWorkspaceSnapshot(records, device, Number.POSITIVE_INFINITY);
  const progress = replayMaterialProgress(records);
  const modules = new Map(snapshot.modules.map((module2) => [module2.name, module2]));
  const robotNames = new Set(snapshot.robots.map((robot) => robot.name));
  const blockingTargets = (robot, wafer) => {
    const targets = nextRouteResources(plan, progress.get(wafer)).filter((target) => !robotNames.has(target));
    if (!targets.length) return [];
    const blocked = targets.filter((target) => {
      const chamber = modules.get(target);
      if (!chamber || chamber.wafers.length < stationCapacity(device, target)) return false;
      return chamber.wafers.some((occupant) => nextRouteResources(plan, progress.get(occupant)).includes(robot.name));
    });
    return blocked.length === targets.length ? blocked : [];
  };
  for (const robot of snapshot.robots) {
    const held = [...robot.wafers].sort(naturalCompare);
    if (robot.capacity === 1 && held.length === 1) {
      const targets = blockingTargets(robot, held[0]);
      if (!targets.length) continue;
      const occupants = [...new Set(targets.flatMap((target) => modules.get(target)?.wafers ?? []))].sort(naturalCompare);
      return {
        Code: "DEADLOCK.SINGLE_ARM_TARGET_FULL",
        Category: "single-arm-target-full",
        Message: `${robot.name} \u7684\u552F\u4E00\u624B\u81C2\u6301\u6709\u6676\u5706 ${held[0]}\uFF0C\u76EE\u6807 ${targets.join("\u3001")} \u88AB\u6676\u5706 ${occupants.join("\u3001")} \u5360\u7528\uFF1B\u5B83\u6CA1\u6709\u7A7A\u624B\u63A5\u8D70\u8154\u5185\u6676\u5706\uFF0C\u6301\u7247\u53C8\u5FC5\u987B\u7B49\u76EE\u6807\u817E\u7A7A\u624D\u80FD\u653E\u4E0B\uFF0C\u5F62\u6210\u76F8\u4E92\u7B49\u5F85\u3002`
      };
    }
    if (robot.capacity === 2 && held.length === 2) {
      const targetsByWafer = held.map((wafer) => blockingTargets(robot, wafer));
      if (targetsByWafer.some((targets2) => !targets2.length)) continue;
      const targets = [...new Set(targetsByWafer.flat())].sort(naturalCompare);
      return {
        Code: "DEADLOCK.DUAL_ARM_TARGETS_FULL",
        Category: "dual-arm-targets-full",
        Message: `${robot.name} \u4E24\u53EA\u624B\u81C2\u6301\u6709\u6676\u5706 ${held.join("\u3001")}\uFF0C\u76EE\u6807 ${targets.join("\u3001")} \u5747\u5DF2\u6EE1\uFF1B\u6CA1\u6709\u7A7A\u624B\u63A5\u8D70\u8154\u5185\u6676\u5706 ${[...new Set(targets.flatMap((target) => modules.get(target)?.wafers ?? []))].sort(naturalCompare).join("\u3001")}\uFF0C\u6301\u7247\u53C8\u5FC5\u987B\u7B49\u76EE\u6807\u817E\u7A7A\u624D\u80FD\u653E\u4E0B\uFF0C\u5F62\u6210\u76F8\u4E92\u7B49\u5F85\u3002`
      };
    }
  }
  return null;
}
function collectElements(root) {
  const required = (id) => {
    const element = root.getElementById(id);
    if (!element) throw new Error(`\u7ED3\u679C\u5206\u6790\u9875\u9762\u7F3A\u5C11\u9875\u9762\u8282\u70B9\uFF1A${id}`);
    return element;
  };
  const optionalSelect = (id, value) => root.getElementById(id) ?? { value, addEventListener: () => void 0 };
  return {
    toolbar: required("visualToolbar"),
    groupAnalysis: required("testGroupAnalysisPanel"),
    empty: required("visualEmpty"),
    playbackEmpty: required("visualPlaybackEmpty"),
    content: required("visualContent"),
    topologyPlayback: required("visualTopologyPlayback"),
    stage: required("visualDeviceStage"),
    /* 独立逻辑测试可使用精简页面夹具；真实页面始终提供该节点。 */
    frontSlotOverview: root.getElementById("visualFrontSlotOverview") ?? { innerHTML: "", style: { setProperty() {
    } } },
    decisionLens: required("visualDecisionLens"),
    actionStatusFilters: Array.from(root.querySelectorAll("[data-action-status-filter]")),
    activeMoves: required("visualActiveMoves"),
    source: required("visualSource"),
    currentTime: required("visualCurrentTime"),
    totalTime: required("visualTotalTime"),
    progressText: required("visualProgressText"),
    moveText: required("visualMoveText"),
    waferText: required("visualWaferText"),
    range: required("visualTimeline"),
    playButton: required("visualPlayButton"),
    speed: required("visualSpeed"),
    fileInput: required("visualFileInput"),
    importButton: root.getElementById("visualImportButton"),
    exportDiagnosticButton: root.getElementById("visualExportDeadlockDiagnostic"),
    performance: required("visualPerformance"),
    performanceWindow: required("performanceWindow")
  };
}
function icon(name) {
  const paths = {
    play: '<path d="M8 5v14l11-7z"/>',
    pause: '<path d="M7 5h4v14H7zM15 5h4v14h-4z"/>',
    robot: '<rect x="5" y="7" width="14" height="11" rx="3"/><path d="M12 3v4M8 12h.01M16 12h.01M9 18v3M15 18v3"/>'
  };
  return `<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">${paths[name]}</svg>`;
}
function candidateDestinations(decision) {
  const destinations = /* @__PURE__ */ new Map();
  for (const candidate of decision?.candidates ?? []) {
    if (!candidate.destination) continue;
    const previous = destinations.get(candidate.destination);
    destinations.set(candidate.destination, {
      count: (previous?.count ?? 0) + 1,
      bestRank: Math.min(previous?.bestRank ?? Number.POSITIVE_INFINITY, candidate.rank),
      preference: Math.max(previous?.preference ?? 0, candidate.policyPreference),
      makespanDelta: candidate.makespanDelta === null ? previous?.makespanDelta ?? null : Math.min(previous?.makespanDelta ?? Number.POSITIVE_INFINITY, candidate.makespanDelta),
      selected: Boolean(previous?.selected || candidate.selected)
    });
  }
  return destinations;
}
function snapshotWithCandidateModules(snapshot, decision, device) {
  const modules = [...snapshot.modules];
  const knownNames = new Set(modules.map((module2) => module2.name));
  const configuredRobotNames = new Set(Object.keys(device?.Robots ?? {}));
  const stationDefinitions = device?.Stations ?? {};
  const hasConfiguredStations = Object.keys(stationDefinitions).length > 0;
  for (const candidate of decision?.candidates ?? []) {
    const name = candidate.destination;
    if (!name || isRobotName(name, configuredRobotNames) || knownNames.has(name)) continue;
    if (hasConfiguredStations && !stationDefinitions[name]) continue;
    const type = String(stationDefinitions[name]?.Type ?? "");
    modules.push({
      name,
      type,
      status: "idle",
      door: "closed",
      wafers: [],
      processedWafers: [],
      loadPortSlots: [],
      loadLockSlots: [],
      slotCapacity: stationSlotCapacity(device, name, isCoolerModule(name, type) ? 3 : 1),
      activeMoveName: "",
      progress: 0,
      environment: isLoadLockName(name, type) ? initialLoadLockEnvironment(device, name) : "",
      loadLockPhase: "",
      isRobotTarget: false
    });
    knownNames.add(name);
  }
  return {
    ...snapshot,
    modules: modules.sort((left, right) => naturalCompare(left.name, right.name))
  };
}
function snapshotWithFullDeviceModules(snapshot, device) {
  const modules = [...snapshot.modules];
  const knownNames = new Set(modules.map((module2) => module2.name));
  const configuredRobotNames = new Set(Object.keys(device?.Robots ?? {}));
  for (const [name, definition] of Object.entries(device?.Stations ?? {})) {
    if (knownNames.has(name) || isRobotName(name, configuredRobotNames)) continue;
    const type = String(definition?.Type ?? "");
    const slotCapacity = stationSlotCapacity(device, name, isCoolerModule(name, type) ? 3 : 1);
    modules.push({
      name,
      type,
      status: "idle",
      door: isDoorlessModule(name, type) ? "doorless" : "closed",
      wafers: [],
      processedWafers: [],
      loadPortSlots: isLoadPortName(name, type) ? Array.from({ length: loadPortCapacity(device, name, 0) }, (_, index) => ({
        slot: index + 1,
        wafer: "",
        processed: false
      })) : [],
      loadLockSlots: [],
      slotCapacity,
      activeMoveName: "",
      progress: 0,
      environment: isLoadLockName(name, type) ? initialLoadLockEnvironment(device, name) : "",
      loadLockPhase: "",
      isRobotTarget: false
    });
    knownNames.add(name);
  }
  return {
    ...snapshot,
    topologyLayout: device ? detectDeviceTopologyLayout(device) : snapshot.topologyLayout,
    modules: modules.sort((left, right) => naturalCompare(left.name, right.name))
  };
}
function topologyGroups(modules) {
  const loadLocks = modules.filter((module2) => isLoadLockName(module2.name, module2.type));
  const loadPorts = modules.filter((module2) => isLoadPortName(module2.name, module2.type));
  const processModules = modules.filter((module2) => isProcessModule(module2.name, module2.type) || isHeaterModule(module2.name, module2.type));
  const assignedNames = new Set([...loadLocks, ...loadPorts, ...processModules].map((module2) => module2.name));
  return {
    processModules,
    loadLocks,
    loadPorts,
    auxiliaryModules: modules.filter((module2) => !assignedNames.has(module2.name))
  };
}
function expandDualProcessChambers(modules) {
  const expanded = [];
  for (const module2 of modules) {
    if (module2.slotCapacity < 2) {
      expanded.push({ view: module2, sourceName: module2.name });
      continue;
    }
    for (let index = 0; index < module2.slotCapacity; index += 1) {
      const wafer = module2.processSlots ? module2.processSlots.find((slot) => slot.slot === index + 1)?.wafer ?? "" : module2.wafers[index] ?? "";
      expanded.push({
        view: {
          ...module2,
          name: `${module2.name}-${index + 1}`,
          wafers: wafer ? [wafer] : [],
          processedWafers: wafer && module2.processedWafers.includes(wafer) ? [wafer] : [],
          slotCapacity: 1
        },
        sourceName: module2.name
      });
    }
  }
  return expanded;
}
function renderWaferToken(wafer, origin, progress, processed = false) {
  const normalizedProgress = Math.max(0, Math.min(1, progress));
  const state = processed ? "processed" : "unprocessed";
  const originLabel = origin || "\u6765\u6E90\u672A\u77E5";
  const surfaceLabel = waferSurfaceLabel(wafer, origin);
  const dummyClass = isDummyWafer(wafer, origin) ? " wafer-dummy" : "";
  return `<span class="wafer-token wafer-${state}${dummyClass}" data-replay-kind="wafer" data-replay-wafer="${escapeHtml2(wafer)}" role="button" tabindex="0" style="--wafer-progress:${normalizedProgress * 360}deg" title="\u6676\u5706 ${escapeHtml2(wafer)}\uFF0C\u6765\u6E90 ${escapeHtml2(originLabel)}\uFF0C${processed ? "\u5DF2\u52A0\u5DE5" : "\u672A\u52A0\u5DE5"}"><span><b class="wafer-origin-label">${escapeHtml2(surfaceLabel)}</b></span></span>`;
}
function moduleDoorSides(module2, role, layout = "single", roleIndex = 0, attachmentId = "") {
  if (module2.door === "doorless") return [];
  if (role === "lock") return ["top", "bottom"];
  if (role === "port") return ["top"];
  const name = module2.name.trim().toUpperCase();
  if (role === "process" && attachmentId) {
    if (attachmentId.endsWith("@left")) return ["right"];
    if (attachmentId.endsWith("@right")) return ["left"];
    if (attachmentId.endsWith("@top")) return ["bottom"];
    if (attachmentId.endsWith("@bottom")) return ["top"];
  }
  if (layout === "cascade" && role === "process") {
    const cascadeDoorSides = [
      ["right"],
      ["left"],
      ["bottom"],
      ["right"],
      ["left"],
      ["left"]
    ];
    return cascadeDoorSides[roleIndex] ?? ["top"];
  }
  if (layout === "dual" && role === "process") {
    const dualDoorSides = [
      ["right"],
      ["right"],
      ["bottom"],
      ["bottom"],
      ["left"],
      ["left"]
    ];
    return dualDoorSides[roleIndex] ?? ["top"];
  }
  if (role === "process") {
    const standardDoorSides = [
      ["right"],
      ["left"],
      ["bottom"],
      ["bottom"],
      ["left"],
      ["left"]
    ];
    return standardDoorSides[roleIndex] ?? ["top"];
  }
  if (name === "HEATER") return ["left"];
  if (["AL", "ALIGNER"].includes(name)) return ["right"];
  if (["CL", "COOLER"].includes(name)) return ["left"];
  return ["top"];
}
function visibleModuleSlots(module2, kind) {
  const recordedSlots = kind === "port" ? module2.loadPortSlots : kind === "lock" ? module2.loadLockSlots : [];
  if (recordedSlots.length) return recordedSlots;
  const slotCount = Math.max(kind === "lock" ? 2 : 1, module2.slotCapacity, module2.wafers.length);
  return Array.from({ length: slotCount }, (_, index) => ({
    slot: index + 1,
    wafer: module2.wafers[index] ?? "",
    processed: module2.processedWafers.includes(module2.wafers[index] ?? "")
  }));
}
function renderFrontSlotOverview(modules, waferOrigins = {}, robots = [], layout = "single", device) {
  const visibleModules = modules.filter((module2) => !isTopologyHiddenModule(module2));
  const moduleNameOrder = (left, right) => {
    const leftName = left.module.name.trim();
    const rightName = right.module.name.trim();
    const leftPort = /^LP(\d+)$/i.exec(leftName);
    const rightPort = /^LP(\d+)$/i.exec(rightName);
    if (leftPort && rightPort) return Number(leftPort[1]) - Number(rightPort[1]);
    if (leftPort) return -1;
    if (rightPort) return 1;
    return leftName.localeCompare(rightName, void 0, { numeric: true });
  };
  const loadPorts = visibleModules.filter((module2) => isLoadPortName(module2.name, module2.type)).map((module2) => ({ module: module2, kind: "port" })).sort(moduleNameOrder);
  const coolers = visibleModules.filter((module2) => isCoolerModule(module2.name, module2.type)).map((module2) => ({ module: module2, kind: "cooler" })).sort(moduleNameOrder);
  const loadLocks = visibleModules.filter((module2) => isLoadLockName(module2.name, module2.type)).map((module2) => ({ module: module2, kind: "lock" })).sort(moduleNameOrder);
  const bridgeNames = layout === "cascade" ? cascadeBridgeLoadLockNames(
    Object.keys(device?.Stations ?? {}).filter((name) => loadLocks.some((item) => item.module.name === name)),
    device,
    robots.filter((robot) => robot.environment === "vacuum").map((robot) => robot.name)
  ) : /* @__PURE__ */ new Set();
  const lockPosition = (item) => moduleTopologyPosition(
    item.module,
    "lock",
    0,
    loadLocks.map((item2) => item2.module),
    layout,
    bridgeNames
  );
  if (robots.length && layout !== "dual") loadLocks.sort((left, right) => lockPosition(left).topPixels - lockPosition(right).topPixels || lockPosition(left).leftPercent - lockPosition(right).leftPercent);
  const splitRows = (items, columns) => Array.from({ length: Math.ceil(items.length / columns) }, (_, index) => items.slice(index * columns, (index + 1) * columns));
  const slotRows = [
    ...splitRows(loadLocks, 2),
    ...splitRows(loadPorts, 2),
    ...splitRows(coolers, 2)
  ].filter((row) => row.length);
  const renderSlots = (slots, module2) => slots.map((slot) => {
    const state = !slot.wafer ? "empty" : slot.processed ? "processed" : "unprocessed";
    const dummy = Boolean(slot.wafer) && isDummyWafer(
      slot.wafer,
      waferOrigins[slot.wafer] ?? `${module2.name}.${slot.slot}`
    );
    const identity = `${module2.name}.${slot.slot}`;
    const detail = slot.wafer ? `${identity} \xB7 \u6676\u5706 ${waferSurfaceLabel(slot.wafer, waferOrigins[slot.wafer] ?? "")}\uFF0C${slot.processed ? "\u5DF2\u52A0\u5DE5" : "\u672A\u52A0\u5DE5"}` : `${identity} \xB7 \u7A7A\u69FD`;
    return `<span class="front-slot is-${state}${dummy ? " is-dummy" : ""}" data-replay-kind="slot" data-replay-name="${escapeHtml2(module2.name)}" data-replay-slot="${slot.slot}" data-replay-wafer="${escapeHtml2(slot.wafer)}" role="button" tabindex="0" title="${escapeHtml2(detail)}" aria-label="${escapeHtml2(detail)}"></span>`;
  }).join("");
  if (!slotRows.length && !robots.length) return "";
  const renderModule2 = ({ module: module2, kind }) => {
    const slots = visibleModuleSlots(module2, kind);
    return `<div class="front-module">
      <strong title="${escapeHtml2(module2.name)}">${escapeHtml2(module2.name)}</strong>
      <div class="front-slot-board" style="--front-slot-count:${slots.length}" role="group" aria-label="${escapeHtml2(`${module2.name} \u6B63\u89C6\u69FD\u4F4D`)}">${renderSlots(slots, module2)}</div>
    </div>`;
  };
  const positionedRows = slotRows.map((row) => {
    const role = row[0].kind === "port" ? "port" : row[0].kind === "lock" ? "lock" : "auxiliary";
    const peers = visibleModules.filter((module2) => role === "port" ? isLoadPortName(module2.name, module2.type) : role === "lock" ? isLoadLockName(module2.name, module2.type) : isCoolerModule(module2.name, module2.type));
    return {
      top: moduleTopologyPosition(row[0].module, role, peers.indexOf(row[0].module), peers, layout, bridgeNames).topPixels,
      category: role === "lock" ? 1 : role === "port" ? 2 : 3,
      markup: `<div class="front-slot-row front-slot-row-${row[0].kind}" style="--front-row-module-count:${row.length}">${row.map(renderModule2).join("")}</div>`
    };
  });
  for (const robot of robots) {
    const peers = robots.filter((item) => item.environment === robot.environment);
    positionedRows.push({
      top: robotTopologyPosition(peers.indexOf(robot), peers.length, robot.environment, layout).topPixels,
      category: 0,
      markup: renderRobotSlotRow(robot, layout === "dual", (slots) => renderSlots(slots, robot), escapeHtml2)
    });
  }
  const content = positionedRows.sort((a, b) => layout === "dual" ? a.category - b.category || (a.category === 0 ? a.top - b.top : 0) : a.top - b.top).map((row) => row.markup).join("");
  return `<div class="topology-front-content" role="group" aria-label="\u8BBE\u5907\u6B63\u89C6\u69FD\u4F4D">${content}</div>`;
}
function renderLoadPortTopView(module2, wafers, accessibleStatus, candidate) {
  const slots = visibleModuleSlots(module2, "port");
  const processed = slots.filter((slot) => slot.wafer && slot.processed).length;
  const unprocessed = slots.filter((slot) => slot.wafer && !slot.processed).length;
  const candidateLabel = candidate ? `\uFF0C${candidate.count} \u4E2A\u53EF\u884C\u52A8\u4F5C` : "";
  const isDummy = isDummyPortName(module2.name) || module2.type.trim().toLowerCase() === "dummyport";
  return `<strong class="equipment-external-name equipment-external-name-port">${escapeHtml2(module2.name)}</strong>
    <article class="equipment-card equipment-port-top-view status-${module2.status} door-${module2.door} ${isDummy ? "is-dummy-port" : ""} ${module2.isRobotTarget ? "is-target" : ""} ${candidate ? "is-candidate-destination" : ""}" aria-label="${escapeHtml2(`${accessibleStatus}\uFF0C\u4FEF\u89C6\u88C5\u8F7D\u53F0\uFF0C\u5171 ${slots.length} \u4E2A\u69FD\u4F4D\uFF0C\u672A\u52A0\u5DE5 ${unprocessed}\uFF0C\u5DF2\u52A0\u5DE5 ${processed}${candidateLabel}`)}">
      <span class="port-top-cassette ${wafers ? "is-occupied" : "is-empty"}">${wafers || "<i></i>"}</span>
    </article>${module2.door === "doorless" ? "" : `<div class="external-module-doors door-${module2.door}" title="${escapeHtml2(DOOR_LABELS[module2.door])}"><i class="external-module-door external-module-door-top"></i></div>`}`;
}
function renderModule(module2, waferOrigins, role, candidate, layout = "single", roleIndex = 0, attachmentId = "") {
  const waferProgress = module2.status === "processing" ? module2.progress : 0;
  const visibleWaferCount = role === "lock" ? 2 : 1;
  const processedWafers = new Set(module2.processedWafers ?? []);
  const wafers = module2.wafers.slice(0, visibleWaferCount).map((wafer) => renderWaferToken(wafer, waferOrigins[wafer] ?? "", waferProgress, processedWafers.has(wafer))).join("");
  const layerCount = role === "lock" && module2.loadLockSlots.length ? module2.loadLockSlots.filter((slot) => slot.wafer).length : module2.wafers.length;
  const overflow = layerCount > visibleWaferCount ? `<span class="wafer-more">+ ${layerCount - visibleWaferCount}</span>` : "";
  const doors = moduleDoorSides(module2, role, layout, roleIndex, attachmentId).map((side) => {
    const state = role === "lock" && (side === "top" || side === "bottom") ? module2.loadLockDoors?.[side] ?? "closed" : module2.door;
    const direction = role === "lock" ? side === "top" ? module2.loadLockDoors?.topLabel ?? "\u771F\u7A7A\u4FA7" : module2.loadLockDoors?.bottomLabel ?? "\u5927\u6C14\u4FA7" : "";
    const label = state === "unknown" ? "\u5F00\u95E8\u65B9\u5411\u672A\u77E5" : DOOR_LABELS[state];
    return `<i class="external-module-door external-module-door-${side} door-${state}" title="${escapeHtml2(`${direction}${label}`)}"></i>`;
  }).join("");
  const accessibleStatus = `${module2.name}\uFF0C${STATUS_LABELS2[module2.status]}\uFF0C${DOOR_LABELS[module2.door]}`;
  const candidateLabel = candidate ? `${candidate.count} \u4E2A\u53EF\u884C\u52A8\u4F5C\uFF0C\u6700\u9AD8\u6A21\u578B\u504F\u597D ${(candidate.preference * 100).toFixed(0)}%` : "";
  if (role === "port") {
    const visibleSlot = visibleModuleSlots(module2, "port").find((slot) => slot.wafer);
    const portWafers = visibleSlot ? renderWaferToken(
      visibleSlot.wafer,
      waferOrigins[visibleSlot.wafer] ?? "",
      waferProgress,
      visibleSlot.processed
    ) : "";
    return renderLoadPortTopView(module2, portWafers, accessibleStatus, candidate);
  }
  if (role === "auxiliary" && isAlignerModule(module2.name, module2.type)) {
    return `<strong class="equipment-external-name equipment-external-name-aligner">${escapeHtml2(module2.name)}</strong>
      <article class="equipment-utility equipment-aligner status-${module2.status} ${module2.isRobotTarget ? "is-target" : ""} ${candidate ? "is-candidate-destination" : ""} ${candidate?.selected ? "is-model-selected" : ""}" aria-label="${escapeHtml2(`${accessibleStatus}${candidateLabel ? `\uFF0C${candidateLabel}` : ""}`)}">
        <div class="aligner-cross ${wafers ? "is-occupied" : "is-empty"}" aria-hidden="true"><i></i><i></i>${wafers}</div>
      </article>`;
  }
  if (role === "auxiliary" && isCoolerModule(module2.name, module2.type)) {
    const coolerSlots = visibleModuleSlots(module2, "cooler");
    const visibleSlot = coolerSlots.find((slot) => slot.wafer) ?? coolerSlots[0];
    const state = !visibleSlot?.wafer ? "empty" : visibleSlot.processed ? "processed" : "unprocessed";
    const label = visibleSlot?.wafer ? `${module2.name}.${visibleSlot.slot}\uFF0C\u6676\u5706 ${visibleSlot.wafer}\uFF0C${visibleSlot.processed ? "\u5DF2\u52A0\u5DE5" : "\u672A\u52A0\u5DE5"}` : `${module2.name}.${visibleSlot?.slot ?? 1}\uFF0C\u7A7A\u69FD`;
    const visibleWafer = visibleSlot?.wafer ? renderWaferToken(
      visibleSlot.wafer,
      waferOrigins[visibleSlot.wafer] ?? "",
      waferProgress,
      visibleSlot.processed
    ) : "";
    return `<strong class="equipment-external-name equipment-external-name-cooler">${escapeHtml2(module2.name)}</strong>
      <article class="equipment-utility equipment-cooler-top-view status-${module2.status} ${module2.isRobotTarget ? "is-target" : ""} ${candidate ? "is-candidate-destination" : ""} ${candidate?.selected ? "is-model-selected" : ""}" aria-label="${escapeHtml2(`${accessibleStatus}\uFF0C\u4FEF\u89C6\u51B7\u5374\u76D8${candidateLabel ? `\uFF0C${candidateLabel}` : ""}`)}">
        <div class="cooler-top-plate" role="group" aria-label="${escapeHtml2(`${module2.name} \u4FEF\u89C6\u51B7\u5374\u76D8`)}"><span class="cooler-top-pocket is-${state}" title="${escapeHtml2(label)}" aria-label="${escapeHtml2(label)}">${visibleWafer}</span></div>
      </article>`;
  }
  const atmosphereLevel = role === "lock" ? module2.loadLockPhase === "pumping" ? 100 - module2.progress * 100 : module2.loadLockPhase === "venting" ? module2.progress * 100 : /大气|ATM|ATR/i.test(module2.environment) ? 100 : 0 : 0;
  const loadLockLayers = role === "lock" ? (() => {
    const slots = visibleModuleSlots(module2, "lock");
    const visibleSlot = slots.find((slot) => slot.wafer) ?? slots[0];
    const state = !visibleSlot?.wafer ? "empty" : visibleSlot.processed ? "processed" : "unprocessed";
    const label = visibleSlot?.wafer ? `${module2.name}.${visibleSlot.slot}\uFF0C\u6676\u5706 ${visibleSlot.wafer}\uFF0C${visibleSlot.processed ? "\u5DF2\u52A0\u5DE5" : "\u672A\u52A0\u5DE5"}` : `${module2.name}.${visibleSlot?.slot ?? 1}\uFF0C\u7A7A\u69FD`;
    const visibleWafer = visibleSlot?.wafer ? renderWaferToken(
      visibleSlot.wafer,
      waferOrigins[visibleSlot.wafer] ?? "",
      waferProgress,
      visibleSlot.processed
    ) : "";
    return `<div class="loadlock-top-chamber" role="group" aria-label="${escapeHtml2(`${module2.name} \u4FEF\u89C6 LoadLock`)}"><span class="loadlock-top-seat is-${state}" title="${escapeHtml2(label)}" aria-label="${escapeHtml2(label)}">${visibleWafer}</span></div>`;
  })() : role === "process" ? `<div class="process-wafer-slot ${wafers ? "is-occupied" : "is-empty"}">${wafers}</div>` : role === "auxiliary" ? `<div class="auxiliary-wafer-slot ${wafers ? "is-occupied" : "is-empty"}">${wafers}</div>` : `<div class="wafer-stack">${wafers}${overflow}</div>`;
  const bodyMarkup = role === "process" ? `<div class="equipment-process-shell"><div class="equipment-body">${loadLockLayers}</div></div>` : `<div class="equipment-body">${loadLockLayers}</div>`;
  const article = `
    <article class="equipment-card equipment-${role} status-${module2.status} door-${module2.door} ${module2.loadLockPhase ? `loadlock-${module2.loadLockPhase}` : ""} ${module2.isRobotTarget ? "is-target" : ""} ${candidate ? "is-candidate-destination" : ""} ${candidate?.selected ? "is-model-selected" : ""}" style="--module-progress:${Math.round(module2.progress * 100)}%;--loadlock-atmosphere:${Math.max(0, Math.min(100, atmosphereLevel)).toFixed(1)}%;--loadlock-atmosphere-ratio:${Math.max(0, Math.min(1, atmosphereLevel / 100)).toFixed(3)}" aria-label="${escapeHtml2(`${accessibleStatus}${candidateLabel ? `\uFF0C${candidateLabel}` : ""}`)}">
       ${bodyMarkup}
    </article>
    <div class="external-module-doors door-${module2.door}" title="${escapeHtml2(DOOR_LABELS[module2.door])}">${doors}</div>`;
  if (role === "process" || role === "auxiliary" || role === "lock") {
    return `<strong class="equipment-external-name">${escapeHtml2(module2.name)}</strong>${article}`;
  }
  return article;
}
var ROBOT_DOUBLE_HOLD_CAPACITY = 2;
var ROBOT_DISPLAY_WAFER_LIMIT = 2;
function renderRobotHub(robot, waferOrigins, environment, angleDegrees, mechanismMarkup) {
  const visibleWafers = robot.wafers.slice(0, ROBOT_DISPLAY_WAFER_LIMIT);
  const capacityLabel = robot.capacity >= ROBOT_DOUBLE_HOLD_CAPACITY ? "\u53CC\u7247\u673A\u68B0\u624B" : "\u5355\u69FD\u673A\u68B0\u624B";
  const holdingLabel = robot.wafers.length ? `\uFF0C\u6301\u6709 ${robot.wafers.length} \u7247\u6676\u5706 ${robot.wafers.join("\u3001")}` : "\uFF0C\u69FD\u4F4D\u4E3A\u7A7A";
  const waferMarkup = visibleWafers.map((wafer, index) => `
    <span class="robot-held-wafer robot-held-wafer-${index}">${renderWaferToken(wafer, waferOrigins[wafer] ?? "", 0, robot.processedWafers.includes(wafer))}</span>`).join("");
  const overflow = robot.wafers.length > ROBOT_DISPLAY_WAFER_LIMIT ? `<span class="robot-held-overflow">+${robot.wafers.length - ROBOT_DISPLAY_WAFER_LIMIT}</span>` : "";
  return `
    <article class="robot-hub robot-hub-${environment} ${robot.busy ? "is-busy" : ""}" style="--robot-arm-angle:${angleDegrees.toFixed(1)}deg" aria-label="${escapeHtml2(robot.name)}\uFF0C${capacityLabel}\uFF0C${robot.busy ? "\u5DE5\u4F5C\u4E2D" : "\u5F85\u547D"}${holdingLabel}">
      <div class="robot-mechanism" aria-hidden="true">
        <span class="robot-base"><i></i></span>
        ${mechanismMarkup === void 0 ? `<span class="robot-arm">
          <i class="robot-arm-beam"></i>
          <span class="robot-end-effector ${visibleWafers.length ? "is-occupied" : "is-empty"}">
            <span class="robot-held-wafers">${waferMarkup}${overflow}</span>
          </span>
        </span>` : mechanismMarkup}
      </div>
    </article>`;
}
var TOPOLOGY_COLUMN_PERCENTAGES = [26, 42, 58, 74];
var TOPOLOGY_ROW_TOP_PIXELS = [52, 154, 256, 358, 460, 562, 664, 786, 929, 1031, 1133];
var TOPOLOGY_VIEWBOX_WIDTH = 1e3;
var TOPOLOGY_ITEM_SIZE = 96;
var TOPOLOGY_PROCESS_WIDTH = 82;
var TOPOLOGY_PROCESS_HEIGHT = 82;
var TOPOLOGY_ROBOT_SIZE = 132;
var TOPOLOGY_WAFER_OCCLUSION_RADII = { process: 24, port: 21, lock: 21, cooler: 16, aligner: 27 };
var TOPOLOGY_LOADLOCK_WIDTH = 82;
var TOPOLOGY_LOADLOCK_HEIGHT = 82;
var TOPOLOGY_LOADLOCK_BRIDGE_GAP = 2;
var TOPOLOGY_EXTERNAL_DOOR_CLEARANCE = 7;
var TOPOLOGY_CASCADE_FRAME_WIDTH = 240;
var TOPOLOGY_CASCADE_VTR1_HEIGHT = 128;
var TOPOLOGY_TIGHT_LOADLOCK_ATTACHMENT_OFFSET = (TOPOLOGY_LOADLOCK_WIDTH + 1) / TOPOLOGY_CASCADE_FRAME_WIDTH;
var TOPOLOGY_LOADPORT_WIDTH = 82;
var TOPOLOGY_LOADPORT_HEIGHT = 82;
var TOPOLOGY_ATMOSPHERE_INTERIOR_INSET = 14;
var TOPOLOGY_BUFFER_WIDTH = 104;
var TOPOLOGY_BUFFER_HEIGHT = 56;
var TOPOLOGY_COOLER_WIDTH = 76;
var TOPOLOGY_COOLER_HEIGHT = 72;
var TOPOLOGY_ALIGNER_WIDTH = 76;
var TOPOLOGY_ALIGNER_HEIGHT = 54;
var TOPOLOGY_LOADLOCK_ROW_TOP_PIXELS = [664, 740];
var TOPOLOGY_ATMOSPHERE_ROW_TOP_PIXELS = 866;
var TOPOLOGY_LOADPORT_ROW_TOP_PIXELS = 1006;
var TOPOLOGY_CANVAS_PADDING = 28;
var TOPOLOGY_EXTERNAL_LABEL_CLEARANCE = 22;
var TOPOLOGY_MACHINE_FRAMES = {
  single: [{
    id: "vacuum-main",
    label: "VTR VACUUM FRAME",
    centerLeftPercent: 50,
    centerTopPixels: 270,
    widthPixels: 240,
    heightPixels: 240,
    shape: "square"
  }],
  dual: [{
    id: "vacuum-main",
    label: "",
    centerLeftPercent: 50,
    centerTopPixels: 270,
    widthPixels: 240,
    heightPixels: 240,
    shape: "square"
  }],
  cascade: [
    {
      id: "vacuum-vtr-2",
      label: "",
      centerLeftPercent: 50,
      centerTopPixels: 230,
      widthPixels: TOPOLOGY_CASCADE_FRAME_WIDTH,
      heightPixels: TOPOLOGY_CASCADE_FRAME_WIDTH,
      shape: "square"
    },
    {
      id: "vacuum-vtr-1",
      label: "",
      centerLeftPercent: 50,
      /* 桥接腔上下两侧均预留外置门空间。 */
      centerTopPixels: 496 + 2 * TOPOLOGY_EXTERNAL_DOOR_CLEARANCE,
      widthPixels: TOPOLOGY_CASCADE_FRAME_WIDTH,
      heightPixels: TOPOLOGY_CASCADE_VTR1_HEIGHT,
      shape: "flat"
    }
  ]
};
var TOPOLOGY_ATMOSPHERE_FRAMES = {
  single: {
    id: "atmosphere-main",
    /* 大气框架仅表达附着边界，不在框内重复显示区域名称。 */
    label: "",
    centerLeftPercent: 50,
    /* LoadLock 作为真空与大气框架之间的桥接腔。 */
    centerTopPixels: 547 + 2 * TOPOLOGY_EXTERNAL_DOOR_CLEARANCE,
    widthPixels: 425,
    heightPixels: 150,
    shape: "atmosphere"
  },
  dual: {
    id: "atmosphere-main",
    label: "",
    centerLeftPercent: 50,
    centerTopPixels: 547 + 2 * TOPOLOGY_EXTERNAL_DOOR_CLEARANCE,
    widthPixels: 425,
    heightPixels: 150,
    shape: "atmosphere"
  },
  cascade: {
    id: "atmosphere-main",
    label: "",
    centerLeftPercent: 50,
    centerTopPixels: 717 + 4 * TOPOLOGY_EXTERNAL_DOOR_CLEARANCE,
    widthPixels: 425,
    heightPixels: 150,
    shape: "atmosphere"
  }
};
var TOPOLOGY_CASCADE_LOCK_ROW_TOP = 597;
var TOPOLOGY_CASCADE_LOCK_ROW_GAP = 80;
var TOPOLOGY_CASCADE_ATM_TOP = 720;
var TOPOLOGY_ATMOSPHERE_LOADPORT_OFFSET = 140;
var TOPOLOGY_CASCADE_LOADPORT_TOP = TOPOLOGY_CASCADE_ATM_TOP + TOPOLOGY_ATMOSPHERE_LOADPORT_OFFSET;
function topologyMachineFrame(layout, index = 0) {
  return TOPOLOGY_MACHINE_FRAMES[layout][index] ?? TOPOLOGY_MACHINE_FRAMES[layout][0];
}
function topologyAtmosphereFrame(layout) {
  return TOPOLOGY_ATMOSPHERE_FRAMES[layout];
}
function topologyFrameAttachment(frame, attachmentId, side, offset, widthPixels, heightPixels) {
  const halfWidthPercent = widthPixels / TOPOLOGY_VIEWBOX_WIDTH * 50;
  const frameWidthPercent = frame.widthPixels / TOPOLOGY_VIEWBOX_WIDTH * 100;
  if (side === "center") {
    return {
      leftPercent: frame.centerLeftPercent,
      topPixels: frame.centerTopPixels,
      widthPixels,
      heightPixels,
      attachmentId,
      fixedLeftOffsetPixels: 0
    };
  }
  const horizontalOffset = offset * frameWidthPercent / 2;
  const verticalOffset = offset * frame.heightPixels / 2;
  return {
    leftPercent: side === "left" ? frame.centerLeftPercent - frameWidthPercent / 2 - halfWidthPercent - TOPOLOGY_EXTERNAL_DOOR_CLEARANCE / TOPOLOGY_VIEWBOX_WIDTH * 100 : side === "right" ? frame.centerLeftPercent + frameWidthPercent / 2 + halfWidthPercent + TOPOLOGY_EXTERNAL_DOOR_CLEARANCE / TOPOLOGY_VIEWBOX_WIDTH * 100 : frame.centerLeftPercent + horizontalOffset,
    topPixels: Math.round(side === "top" ? frame.centerTopPixels - frame.heightPixels / 2 - heightPixels / 2 - TOPOLOGY_EXTERNAL_DOOR_CLEARANCE : side === "bottom" ? frame.centerTopPixels + frame.heightPixels / 2 + heightPixels / 2 + TOPOLOGY_EXTERNAL_DOOR_CLEARANCE : frame.centerTopPixels + verticalOffset),
    widthPixels,
    heightPixels,
    attachmentId,
    fixedLeftOffsetPixels: side === "left" ? -frame.widthPixels / 2 - widthPixels / 2 - TOPOLOGY_EXTERNAL_DOOR_CLEARANCE : side === "right" ? frame.widthPixels / 2 + widthPixels / 2 + TOPOLOGY_EXTERNAL_DOOR_CLEARANCE : horizontalOffset / 100 * TOPOLOGY_VIEWBOX_WIDTH
  };
}
function topologyVacuumAtmosphereLoadLockBridge(layout, lockIndex, atmosphereOffset) {
  const vacuumFrame = layout === "cascade" ? topologyMachineFrame("cascade", 1) : topologyMachineFrame(layout);
  const atmosphereFrame = topologyAtmosphereFrame(layout);
  const vacuumOffset = atmosphereOffset * atmosphereFrame.widthPixels / vacuumFrame.widthPixels;
  const vacuumAttachment = topologyFrameAttachment(
    vacuumFrame,
    `${vacuumFrame.id}-loadlock-${lockIndex + 1}@bottom`,
    "bottom",
    vacuumOffset,
    TOPOLOGY_LOADLOCK_WIDTH,
    TOPOLOGY_LOADLOCK_HEIGHT
  );
  const atmosphereAttachment = topologyFrameAttachment(
    atmosphereFrame,
    `${atmosphereFrame.id}-loadlock-${lockIndex + 1}@top`,
    "top",
    atmosphereOffset,
    TOPOLOGY_LOADLOCK_WIDTH,
    TOPOLOGY_LOADLOCK_HEIGHT
  );
  return {
    ...vacuumAttachment,
    /* 两端框架的中心距由常量固定；保留大气锚点的纵坐标以表达两侧相同的门条间距。 */
    topPixels: atmosphereAttachment.topPixels,
    attachmentId: `${vacuumAttachment.attachmentId}|${atmosphereAttachment.attachmentId}`
  };
}
function topologyTightLoadLockOffsets(count, frameWidthPixels) {
  if (count <= 1) return [0];
  const centerSpacing = TOPOLOGY_LOADLOCK_WIDTH + TOPOLOGY_LOADLOCK_BRIDGE_GAP;
  const offsetStep = centerSpacing / (frameWidthPixels / 2);
  return Array.from(
    { length: count },
    (_, index) => (index - (count - 1) / 2) * offsetStep
  );
}
function topologyFrameUpperUtilityAttachment(frame, attachmentId, horizontal, widthPixels, heightPixels) {
  const horizontalOffset = frame.widthPixels / 2 - TOPOLOGY_ATMOSPHERE_INTERIOR_INSET - widthPixels / 2;
  return {
    leftPercent: frame.centerLeftPercent + (horizontal === "left" ? -horizontalOffset : horizontalOffset) / TOPOLOGY_VIEWBOX_WIDTH * 100,
    topPixels: frame.centerTopPixels - frame.heightPixels / 2 - heightPixels / 2 - TOPOLOGY_LOADLOCK_BRIDGE_GAP,
    widthPixels,
    heightPixels,
    attachmentId,
    fixedLeftOffsetPixels: horizontal === "left" ? -horizontalOffset : horizontalOffset
  };
}
function distributedTopologyColumns(count) {
  if (count <= 1) return [50];
  if (count === 2) return [40, 60];
  if (count === 3) return [30, 50, 70];
  return Array.from({ length: count }, (_, index) => 20 + index * 60 / (count - 1));
}
function isMultiProcessChamberType(value) {
  const type = String(value ?? "").trim().toLowerCase().replace(/[\s_-]+/g, "");
  return type.includes("multiprocesschamber") || (type.includes("multi") || type.includes("dual") || type.includes("double")) && (type.includes("process") || type.includes("chamber"));
}
function detectTopologyLayout(modules, robotCount) {
  if (robotCount > 2 && modules.some((module2) => isLoadLockName(module2.name, module2.type) && /^(UBR|DBR)$/i.test(module2.name))) return "cascade";
  const hasMultiProcessChamber = modules.some((module2) => isMultiProcessChamberType(module2.type));
  return hasMultiProcessChamber ? "dual" : "single";
}
function detectDeviceTopologyLayout(device) {
  const vacuumRobots = Object.entries(device?.Robots ?? {}).filter(([name, definition]) => robotEnvironment(name, definition) === "vacuum");
  const hasBridgeLoadLock = vacuumRobots.length >= 2 && Object.entries(device?.Stations ?? {}).some(([name, station2]) => {
    if (!isLoadLockName(name, String(station2.Type ?? ""))) return false;
    const linkedRobots = vacuumRobots.filter(([robotName, robot]) => configurationReferencesName(station2, robotName) || configurationReferencesName(robot, name));
    return linkedRobots.length >= 2 || linkedRobots.length === 0 && /^(UBR|DBR)$/i.test(name);
  });
  if (hasBridgeLoadLock) return "cascade";
  const hasMultiProcessChamber = Object.values(device?.Stations ?? {}).some((station2) => {
    const type = String(station2.Type ?? "");
    return isMultiProcessChamberType(type) || /process|chamber/i.test(type) && finiteNumber3(station2.Capacity, 1) > 1;
  });
  return hasMultiProcessChamber ? "dual" : "single";
}
function configurationReferencesName(value, name) {
  if (typeof value === "string") return value === name;
  if (!value || typeof value !== "object") return false;
  if (Array.isArray(value)) return value.some((item) => configurationReferencesName(item, name));
  return Object.entries(value).some(([key, item]) => key === name || configurationReferencesName(item, name));
}
function cascadeBridgeLoadLockNames(orderedLoadLockNames, device, vacuumRobotNames) {
  const structurallyLinked = orderedLoadLockNames.filter((loadLockName) => {
    const station2 = device?.Stations?.[loadLockName];
    const linkedVacuumRobots = vacuumRobotNames.filter((robotName) => configurationReferencesName(station2, robotName) || configurationReferencesName(device?.Robots?.[robotName], loadLockName));
    return linkedVacuumRobots.length >= 2;
  });
  if (structurallyLinked.length) return new Set(structurallyLinked);
  const namedBridges = orderedLoadLockNames.filter((name) => /^(?:UBR|DBR)(?:[_-]?\d+)?$/i.test(name.trim())).sort((left, right) => {
    const rank = (name) => /^UBR/i.test(name.trim()) ? 0 : 1;
    return rank(left) - rank(right) || naturalCompare(left, right);
  });
  return new Set(namedBridges.length ? namedBridges : orderedLoadLockNames.slice(4));
}
function moduleTopologyPosition(module2, role, index, roleModules, layout, bridgeLoadLockNames = /* @__PURE__ */ new Set()) {
  const name = module2.name.trim().toUpperCase();
  const roleCount = roleModules.length;
  const column = TOPOLOGY_COLUMN_PERCENTAGES;
  const row = TOPOLOGY_ROW_TOP_PIXELS;
  if (layout === "cascade" && role === "process") {
    const ordered = [...roleModules].filter((item) => !isHeaterModule(item.name, item.type)).sort((left, right) => naturalCompare(left.name, right.name));
    const layoutIndex = Math.max(0, ordered.findIndex((item) => item.name === module2.name));
    const upperFrame = topologyMachineFrame("cascade", 0);
    const lowerFrame = topologyMachineFrame("cascade", 1);
    const positions = [
      topologyFrameAttachment(lowerFrame, "vtr-1-process-left@left", "left", 0, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT),
      topologyFrameAttachment(lowerFrame, "vtr-1-process-right@right", "right", 0, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT),
      topologyFrameAttachment(upperFrame, "vtr-2-process-left-lower@left", "left", 0.55, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT),
      topologyFrameAttachment(upperFrame, "vtr-2-process-top-left@top", "top", -0.45, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT),
      topologyFrameAttachment(upperFrame, "vtr-2-process-right-upper@right", "right", -0.45, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT)
    ];
    const position = positions[layoutIndex] ?? {
      leftPercent: distributedTopologyColumns(roleCount)[layoutIndex] ?? 50,
      topPixels: TOPOLOGY_ROW_TOP_PIXELS[0] - Math.floor(layoutIndex / Math.max(roleCount, 1)) * 112
    };
    return { ...position, widthPixels: TOPOLOGY_PROCESS_WIDTH, heightPixels: TOPOLOGY_PROCESS_HEIGHT };
  }
  if (layout === "dual" && role === "process") {
    const dualBaseName = module2.name.replace(/-\d+$/, "");
    const dualSlotIndex = Math.max(0, Number(/-(\d+)$/.exec(module2.name)?.[1] ?? "1") - 1);
    const dualBaseNames = [...new Set(roleModules.map((item) => item.name.replace(/-\d+$/, "")))].sort(naturalCompare);
    const dualBaseIndex = Math.max(0, dualBaseNames.indexOf(dualBaseName));
    const frame = topologyMachineFrame("dual");
    const dualLayout = [
      [
        topologyFrameAttachment(frame, "dual-pm1-upper@left", "left", -0.38, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT),
        topologyFrameAttachment(frame, "dual-pm1-lower@left", "left", 0.38, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT)
      ],
      [
        topologyFrameAttachment(frame, "dual-pm2-left@top", "top", -0.5, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT),
        topologyFrameAttachment(frame, "dual-pm2-right@top", "top", 0.5, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT)
      ],
      [
        topologyFrameAttachment(frame, "dual-pm3-upper@right", "right", -0.38, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT),
        topologyFrameAttachment(frame, "dual-pm3-lower@right", "right", 0.38, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT)
      ]
    ];
    const position = dualLayout[dualBaseIndex]?.[dualSlotIndex] ?? {
      leftPercent: distributedTopologyColumns(roleCount)[dualBaseIndex] ?? 50,
      topPixels: TOPOLOGY_ROW_TOP_PIXELS[3]
    };
    return { ...position, widthPixels: TOPOLOGY_PROCESS_WIDTH, heightPixels: TOPOLOGY_PROCESS_HEIGHT };
  }
  if (role === "process") {
    const frame = topologyMachineFrame("single");
    if (isHeaterModule(module2.name, module2.type)) {
      return topologyFrameAttachment(
        frame,
        "single-heater-top-left@top",
        "top",
        -0.5,
        TOPOLOGY_PROCESS_WIDTH,
        TOPOLOGY_PROCESS_HEIGHT
      );
    }
    const ordered = [...roleModules].filter((item) => !isHeaterModule(item.name, item.type)).sort((left, right) => naturalCompare(left.name, right.name));
    const layoutIndex = Math.max(0, ordered.findIndex((item) => item.name === module2.name));
    const positions = [
      topologyFrameAttachment(frame, "single-process-left-upper@left", "left", -0.32, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT),
      topologyFrameAttachment(frame, "single-process-left-lower@left", "left", 0.48, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT),
      topologyFrameAttachment(frame, "single-process-right-upper@right", "right", -0.32, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT),
      topologyFrameAttachment(frame, "single-process-right-lower@right", "right", 0.48, TOPOLOGY_PROCESS_WIDTH, TOPOLOGY_PROCESS_HEIGHT)
    ];
    const position = positions[layoutIndex] ?? {
      leftPercent: distributedTopologyColumns(roleCount)[layoutIndex] ?? 50,
      topPixels: TOPOLOGY_ROW_TOP_PIXELS[3]
    };
    return { ...position, widthPixels: TOPOLOGY_PROCESS_WIDTH, heightPixels: TOPOLOGY_PROCESS_HEIGHT };
  }
  if (layout === "cascade" && role === "lock" && bridgeLoadLockNames.has(module2.name)) {
    const orderedBridges = [...bridgeLoadLockNames];
    const bridgeIndex = Math.max(0, orderedBridges.indexOf(module2.name));
    return topologyFrameAttachment(
      topologyMachineFrame("cascade", 0),
      bridgeIndex % 2 === 0 ? "cascade-bridge-left" : "cascade-bridge-right",
      "bottom",
      bridgeIndex % 2 === 0 ? -TOPOLOGY_TIGHT_LOADLOCK_ATTACHMENT_OFFSET : TOPOLOGY_TIGHT_LOADLOCK_ATTACHMENT_OFFSET,
      TOPOLOGY_LOADLOCK_WIDTH,
      TOPOLOGY_LOADLOCK_HEIGHT
    );
  }
  if (role === "lock") {
    const canonicalOrder = layout === "dual" ? { LC: 0, LA: 1, LB: 2, LD: 3 } : { LA: 0, LB: 1, LC: 2, LD: 3 };
    const atmosphereLoadLocks = layout === "cascade" ? roleModules.filter((item) => !bridgeLoadLockNames.has(item.name)) : roleModules;
    const orderedLoadLocks = [...atmosphereLoadLocks].sort((left, right) => {
      const leftName = left.name.trim().toUpperCase();
      const rightName = right.name.trim().toUpperCase();
      const leftRank = canonicalOrder[leftName] ?? 100;
      const rightRank = canonicalOrder[rightName] ?? 100;
      return leftRank - rightRank || naturalCompare(left.name, right.name);
    });
    const gridIndex = Math.max(0, orderedLoadLocks.findIndex((item) => item.name === module2.name));
    if ((layout === "single" || layout === "dual" || layout === "cascade") && gridIndex < 4) {
      const atmosphereLockCount = orderedLoadLocks.length;
      const offsets = topologyTightLoadLockOffsets(
        atmosphereLockCount,
        topologyAtmosphereFrame(layout).widthPixels
      );
      return topologyVacuumAtmosphereLoadLockBridge(
        layout,
        gridIndex,
        offsets[gridIndex] ?? 0
      );
    }
    const loadLockRowTop = layout === "cascade" ? TOPOLOGY_CASCADE_LOCK_ROW_TOP : TOPOLOGY_LOADLOCK_ROW_TOP_PIXELS[0];
    const loadLockRowGap = layout === "cascade" ? TOPOLOGY_CASCADE_LOCK_ROW_GAP : TOPOLOGY_LOADLOCK_ROW_TOP_PIXELS[1] - TOPOLOGY_LOADLOCK_ROW_TOP_PIXELS[0];
    return {
      leftPercent: gridIndex % 2 === 0 ? 40 : 60,
      topPixels: loadLockRowTop + Math.floor(gridIndex / 2) * loadLockRowGap,
      widthPixels: TOPOLOGY_LOADLOCK_WIDTH,
      heightPixels: TOPOLOGY_LOADLOCK_HEIGHT
    };
  }
  if (role === "port") {
    const canonicalOrder = { LP1: 0, LP2: 1, LP3: 2, LP4: 3 };
    const orderedPorts = [...roleModules].sort((left, right) => {
      const leftDummy = isDummyPortName(left.name) || left.type.trim().toLowerCase() === "dummyport";
      const rightDummy = isDummyPortName(right.name) || right.type.trim().toLowerCase() === "dummyport";
      if (leftDummy !== rightDummy) return leftDummy ? 1 : -1;
      const leftRank = canonicalOrder[left.name.trim().toUpperCase()] ?? 100;
      const rightRank = canonicalOrder[right.name.trim().toUpperCase()] ?? 100;
      return leftRank - rightRank || naturalCompare(left.name, right.name);
    });
    const portIndex = Math.max(0, orderedPorts.findIndex((item) => item.name === module2.name));
    if (portIndex < 4) {
      const offsets = orderedPorts.length <= 1 ? [0] : orderedPorts.length === 2 ? [-0.3, 0.3] : orderedPorts.length === 3 ? [-0.6, 0, 0.6] : [-0.7, -0.233, 0.233, 0.7];
      return topologyFrameAttachment(
        topologyAtmosphereFrame(layout),
        `atmosphere-port-${portIndex + 1}@bottom`,
        "bottom",
        offsets[portIndex] ?? 0,
        TOPOLOGY_LOADPORT_WIDTH,
        TOPOLOGY_LOADPORT_HEIGHT
      );
    }
    const portColumns = roleCount === 5 ? [26, 38, 50, 62, 74] : roleCount <= column.length ? column : Array.from({ length: roleCount }, (_, current) => 20 + current * 60 / (roleCount - 1));
    const loadPortTop = layout === "cascade" ? TOPOLOGY_CASCADE_LOADPORT_TOP : TOPOLOGY_LOADPORT_ROW_TOP_PIXELS;
    return {
      leftPercent: portColumns[portIndex] ?? column[0],
      topPixels: loadPortTop,
      widthPixels: TOPOLOGY_LOADPORT_WIDTH,
      heightPixels: TOPOLOGY_LOADPORT_HEIGHT
    };
  }
  if (isAlignerModule(module2.name, module2.type)) {
    if (layout === "dual") return topologyFrameAttachment(
      topologyAtmosphereFrame(layout),
      "atmosphere-aligner@left",
      "left",
      0,
      TOPOLOGY_ALIGNER_WIDTH,
      TOPOLOGY_ALIGNER_HEIGHT
    );
    return topologyFrameUpperUtilityAttachment(
      topologyAtmosphereFrame(layout),
      "atmosphere-aligner-top-left@top",
      "left",
      TOPOLOGY_ALIGNER_WIDTH,
      TOPOLOGY_ALIGNER_HEIGHT
    );
  }
  if (role === "auxiliary" && isCoolerModule(module2.name, module2.type)) {
    if (layout === "dual") return topologyFrameAttachment(
      topologyAtmosphereFrame(layout),
      "atmosphere-cooler@right",
      "right",
      0,
      TOPOLOGY_COOLER_WIDTH,
      TOPOLOGY_COOLER_HEIGHT
    );
    return topologyFrameUpperUtilityAttachment(
      topologyAtmosphereFrame(layout),
      "atmosphere-cooler-top-right@top",
      "right",
      TOPOLOGY_COOLER_WIDTH,
      TOPOLOGY_COOLER_HEIGHT
    );
  }
  if (role === "auxiliary" && isBufferModule(module2.name, module2.type)) {
    const atmosphereTop = layout === "cascade" ? TOPOLOGY_CASCADE_ATM_TOP : TOPOLOGY_ATMOSPHERE_ROW_TOP_PIXELS;
    const rightUtilities = roleModules.filter((item) => isBufferModule(item.name, item.type)).sort((left, right) => naturalCompare(left.name, right.name));
    const utilityIndex = Math.max(0, rightUtilities.findIndex((item) => item.name === module2.name));
    const utilityTop = atmosphereTop + utilityIndex * 68;
    return {
      leftPercent: 90,
      topPixels: utilityTop,
      widthPixels: TOPOLOGY_BUFFER_WIDTH,
      heightPixels: TOPOLOGY_BUFFER_HEIGHT
    };
  }
  if (role === "auxiliary") {
    const perRow = 6;
    const rowIndex = Math.floor(index / perRow);
    const columnIndex = index % perRow;
    const columnsInRow = Math.max(1, Math.min(perRow, roleCount - rowIndex * perRow));
    const rowGap = row[1] - row[0];
    return {
      leftPercent: distributedTopologyColumns(columnsInRow)[columnIndex] ?? 50,
      topPixels: TOPOLOGY_LOADPORT_ROW_TOP_PIXELS + row[1] - row[0] + rowIndex * rowGap
    };
  }
  const fallbackRow = role === "process" ? row[3] : row[7];
  return {
    leftPercent: distributedTopologyColumns(Math.max(roleCount, 1))[index] ?? 50,
    topPixels: fallbackRow,
    ...role === "process" ? { widthPixels: TOPOLOGY_PROCESS_WIDTH, heightPixels: TOPOLOGY_PROCESS_HEIGHT } : {}
  };
}
function robotTopologyPosition(robotIndex, robotCount, environment, layout) {
  if (environment === "atmosphere") {
    const atmosphereFrame = topologyAtmosphereFrame(layout);
    if (robotCount > 1) {
      return {
        leftPercent: distributedTopologyColumns(robotCount)[robotIndex] ?? 50,
        topPixels: atmosphereFrame.centerTopPixels,
        widthPixels: TOPOLOGY_ROBOT_SIZE,
        heightPixels: TOPOLOGY_ROBOT_SIZE
      };
    }
    return topologyFrameAttachment(
      atmosphereFrame,
      "atr-center",
      "center",
      0,
      TOPOLOGY_ROBOT_SIZE,
      TOPOLOGY_ROBOT_SIZE
    );
  }
  if (layout === "cascade") {
    const frame = topologyMachineFrame("cascade", robotIndex === 0 ? 1 : 0);
    return topologyFrameAttachment(
      frame,
      robotIndex === 0 ? "vtr-1-center" : `vtr-2-center-${robotIndex}`,
      "center",
      0,
      TOPOLOGY_ROBOT_SIZE,
      TOPOLOGY_ROBOT_SIZE
    );
  }
  if (layout === "dual") {
    return topologyFrameAttachment(
      topologyMachineFrame("dual"),
      "dual-robot-center",
      "center",
      0,
      TOPOLOGY_ROBOT_SIZE,
      TOPOLOGY_ROBOT_SIZE
    );
  }
  return topologyFrameAttachment(
    topologyMachineFrame("single"),
    "single-robot-center",
    "center",
    0,
    TOPOLOGY_ROBOT_SIZE,
    TOPOLOGY_ROBOT_SIZE
  );
}
function interpolatedRobotAngle(start, end, progress) {
  let delta = (end - start) % (Math.PI * 2);
  if (delta > Math.PI) delta -= Math.PI * 2;
  if (delta < -Math.PI) delta += Math.PI * 2;
  return start + delta * Math.max(0, Math.min(1, progress));
}
function robotLoadLockPortal(robotName, moduleName, modulePositions, environment) {
  const normalizedModule = moduleName.trim().toUpperCase();
  const isAtmosphereRobot = environment ? environment === "atmosphere" : /^(ATR|ATM)/i.test(robotName);
  const isVacuumRobot = environment ? environment === "vacuum" : /^(VTR|VTM|VAC)/i.test(robotName);
  if (!isAtmosphereRobot && !isVacuumRobot) return moduleName;
  const preferred = ["LA", "LC"].includes(normalizedModule) ? isAtmosphereRobot ? "LC" : "LA" : ["LB", "LD"].includes(normalizedModule) ? isAtmosphereRobot ? "LD" : "LB" : moduleName;
  return modulePositions.has(preferred) ? preferred : moduleName;
}
function robotTargetTopologyPosition(robot, moduleName, modulePositions) {
  const normalizedModule = moduleName.trim().toUpperCase();
  if (robot.environment === "vacuum" && ["LA", "LB"].includes(normalizedModule)) {
    const leftLoadLock = modulePositions.get("LA");
    const rightLoadLock = modulePositions.get("LB");
    if (leftLoadLock && rightLoadLock) {
      return {
        leftPercent: (leftLoadLock.leftPercent + rightLoadLock.leftPercent) / 2,
        topPixels: (leftLoadLock.topPixels + rightLoadLock.topPixels) / 2,
        widthPixels: 0,
        heightPixels: 0
      };
    }
  }
  const portal = robotLoadLockPortal(robot.name, moduleName, modulePositions, robot.environment);
  return modulePositions.get(portal);
}
function selectedDecisionCandidate(decision) {
  if (!decision) return null;
  return decision.candidates.find((candidate) => candidate.selected) ?? decision.candidates.find((candidate) => candidate.actionId === decision.selectedActionId) ?? decision.candidates.find((candidate) => candidate.executed) ?? null;
}
function decisionTargetForRobot(robot, decision) {
  const candidate = selectedDecisionCandidate(decision);
  if (!candidate || candidate.robot !== robot.name) return "";
  if (candidate.source === robot.name) return candidate.destination;
  if (candidate.destination === robot.name) return candidate.source;
  return candidate.destination || candidate.source;
}
function isModuleFilteredOut(module2, hiddenFilters) {
  if (!hiddenFilters?.size) return false;
  const normalized = module2.name.trim().toUpperCase();
  const type = module2.type.trim().toLowerCase();
  return hiddenFilters.has("aligner") && (/^(AL|ALIGNER)$/.test(normalized) || type === "aligner") || hiddenFilters.has("cooler") && (/^(CL|COOL(?:ER)?)$/.test(normalized) || type === "cooler");
}
function renderEquipmentTopology(snapshot, decision, hiddenFilters, device) {
  const layout = device ? detectDeviceTopologyLayout(device) : snapshot.topologyLayout ?? detectTopologyLayout(snapshot.modules, snapshot.robots.length);
  const projection = projectTopologyTransfers(snapshot, device);
  const visibleModules = projection.modules.filter((module2) => !isTopologyHiddenModule(module2) && !isModuleFilteredOut(module2, hiddenFilters));
  const groups = topologyGroups(visibleModules);
  const destinations = candidateDestinations(decision);
  const atmosphereRobots = snapshot.robots.filter((robot) => robot.environment === "atmosphere" || !robot.environment && /^(ATR|ATM)/i.test(robot.name));
  const atmosphereNames = new Set(atmosphereRobots.map((robot) => robot.name));
  const vacuumRobots = snapshot.robots.filter((robot) => !atmosphereNames.has(robot.name));
  const machineFrames = TOPOLOGY_MACHINE_FRAMES[layout].map((frame) => ({ ...frame }));
  const processChamberViews = layout === "dual" ? expandDualProcessChambers(groups.processModules) : groups.processModules.map((module2) => ({ view: module2, sourceName: module2.name }));
  const processSourceNames = new Map(processChamberViews.map((item) => [item.view.name, item.sourceName]));
  const loadLockNameSet = new Set(groups.loadLocks.map((module2) => module2.name));
  const configuredLoadLockOrder = Object.keys(device?.Stations ?? {}).filter((name) => loadLockNameSet.has(name));
  const orderedLoadLockNames = configuredLoadLockOrder.length === groups.loadLocks.length ? configuredLoadLockOrder : groups.loadLocks.map((module2) => module2.name);
  const bridgeLoadLockNames = layout === "cascade" ? cascadeBridgeLoadLockNames(
    orderedLoadLockNames,
    device,
    vacuumRobots.map((robot) => robot.name)
  ) : /* @__PURE__ */ new Set();
  const modulePositions = /* @__PURE__ */ new Map();
  const positionModuleGroup = (modules, role) => modules.forEach((module2, index) => {
    const position = moduleTopologyPosition(module2, role, index, modules, layout, bridgeLoadLockNames);
    modulePositions.set(module2.name, position);
  });
  positionModuleGroup(processChamberViews.map((item) => item.view), "process");
  positionModuleGroup(groups.loadLocks, "lock");
  positionModuleGroup(groups.loadPorts, "port");
  positionModuleGroup(groups.auxiliaryModules, "auxiliary");
  if (layout === "dual") {
    for (const item of processChamberViews) {
      if (item.view.name === item.sourceName) continue;
      const first = modulePositions.get(`${item.sourceName}-1`);
      const second = modulePositions.get(`${item.sourceName}-2`);
      if (first && second) {
        modulePositions.set(item.sourceName, {
          leftPercent: (first.leftPercent + second.leftPercent) / 2,
          topPixels: (first.topPixels + second.topPixels) / 2,
          widthPixels: TOPOLOGY_PROCESS_WIDTH,
          heightPixels: TOPOLOGY_PROCESS_HEIGHT
        });
      }
    }
  }
  const robotPositions = /* @__PURE__ */ new Map();
  const positionRobotGroup = (robots, environment) => robots.forEach((robot, index) => {
    const position = robotTopologyPosition(index, robots.length, environment, layout);
    robotPositions.set(robot.name, position);
  });
  positionRobotGroup(vacuumRobots, "vacuum");
  positionRobotGroup(atmosphereRobots, "atmosphere");
  const atmosphereFrame = { ...topologyAtmosphereFrame(layout) };
  const allPositions = [
    ...modulePositions.values(),
    ...robotPositions.values(),
    ...machineFrames.map((frame) => ({
      leftPercent: frame.centerLeftPercent,
      topPixels: frame.centerTopPixels,
      widthPixels: frame.widthPixels,
      heightPixels: frame.heightPixels
    })),
    {
      leftPercent: atmosphereFrame.centerLeftPercent,
      topPixels: atmosphereFrame.centerTopPixels,
      widthPixels: atmosphereFrame.widthPixels,
      heightPixels: atmosphereFrame.heightPixels
    }
  ];
  const minimumTop = allPositions.length ? Math.min(...allPositions.map((position) => position.topPixels - (position.heightPixels ?? TOPOLOGY_ITEM_SIZE) / 2)) : 0;
  const maximumBottom = allPositions.length ? Math.max(...allPositions.map((position) => position.topPixels + (position.heightPixels ?? TOPOLOGY_ITEM_SIZE) / 2)) : TOPOLOGY_ITEM_SIZE;
  const verticalOffset = TOPOLOGY_CANVAS_PADDING - minimumTop;
  const canvasHeight = Math.max(
    520,
    Math.ceil(maximumBottom + verticalOffset + TOPOLOGY_CANVAS_PADDING + TOPOLOGY_EXTERNAL_LABEL_CLEARANCE)
  );
  for (const [name, position] of modulePositions) {
    modulePositions.set(name, { ...position, topPixels: position.topPixels + verticalOffset });
  }
  for (const [name, position] of robotPositions) {
    robotPositions.set(name, { ...position, topPixels: position.topPixels + verticalOffset });
  }
  machineFrames.forEach((frame) => {
    frame.centerTopPixels += verticalOffset;
  });
  atmosphereFrame.centerTopPixels += verticalOffset;
  const machineAreaMarkup = "";
  const machineFrameMarkup = [...machineFrames, atmosphereFrame].map((frame) => {
    const frameAnchors = ["top", "right", "bottom", "left"].flatMap((edge) => [1, 2].map((index) => `<i class="topology-frame-anchor topology-frame-anchor-${edge} topology-frame-anchor-${index}" data-anchor-id="${escapeHtml2(frame.id)}-${edge}-${index}" data-anchor-edge="${edge}" aria-hidden="true"></i>`)).join("");
    return `
    <div class="topology-machine-frame topology-machine-frame-${frame.shape}" data-frame-id="${escapeHtml2(frame.id)}" style="--frame-left:${frame.centerLeftPercent}%;--frame-top:${frame.centerTopPixels}px;--frame-width:${frame.widthPixels}px;--frame-height:${frame.heightPixels}px" aria-hidden="true">
      ${frame.label ? `<span>${escapeHtml2(frame.label)}</span>` : ""}
      ${frameAnchors}
    </div>`;
  }).join("");
  const attachmentPointMarkup = [...modulePositions.values(), ...robotPositions.values()].filter((position) => position.attachmentId).map((position) => `<i class="topology-attachment-point" data-attachment-id="${escapeHtml2(position.attachmentId ?? "")}" style="--attachment-left:${position.leftPercent}%;--attachment-top:${position.topPixels}px" aria-hidden="true"></i>`).join("");
  const renderModuleGroup = (modules, role) => modules.map((module2, roleIndex) => {
    const position = modulePositions.get(module2.name);
    if (!position) return "";
    const candidateSource = processSourceNames.get(module2.name) ?? module2.name;
    const physicalSlot = candidateSource !== module2.name ? Number(module2.name.slice(candidateSource.length + 1)) : 0;
    const lowerSingleChamber = layout === "single" && role === "process" && /^PM(?:2|4)$/i.test(module2.name);
    const lowerPairedChamber = physicalSlot === 2 && /@(left|right)$/.test(position.attachmentId ?? "");
    const nameSide = role === "auxiliary" && isCoolerModule(module2.name, module2.type) ? "right" : role === "port" || lowerSingleChamber || lowerPairedChamber ? "bottom" : "top";
    const fixedLeft = position.fixedLeftOffsetPixels === void 0 ? "" : `;--fixed-left:calc(50% ${position.fixedLeftOffsetPixels < 0 ? "-" : "+"} ${Math.abs(position.fixedLeftOffsetPixels)}px)`;
    return `<div class="reference-module-position" data-replay-kind="${physicalSlot ? "slot" : "module"}" data-replay-name="${escapeHtml2(candidateSource)}"${physicalSlot ? ` data-replay-slot="${physicalSlot}"` : ""} data-topology-name-side="${nameSide}" role="button" tabindex="0" aria-label="\u67E5\u770B ${escapeHtml2(module2.name)} \u4FE1\u606F" style="--module-left:${position.leftPercent}%;--module-top:${position.topPixels}px${fixedLeft}">${renderModule(module2, snapshot.waferOrigins, role, destinations.get(candidateSource), layout, roleIndex, position.attachmentId)}</div>`;
  }).join("");
  const moduleMarkup = [
    renderModuleGroup(processChamberViews.map((item) => item.view), "process"),
    renderModuleGroup(groups.loadLocks, "lock"),
    renderModuleGroup(groups.loadPorts, "port"),
    renderModuleGroup(groups.auxiliaryModules, "auxiliary")
  ].join("");
  const renderRobotGroup = (robots, environment) => robots.map((robot) => {
    const originalPosition = robotPositions.get(robot.name);
    if (!originalPosition) return "";
    const position = { ...originalPosition };
    if (environment === "atmosphere" && robot.railMotion?.target) {
      const motion = robot.railMotion;
      const source = modulePositions.get(motion.source);
      const destination = modulePositions.get(motion.target);
      const sourceX = source?.fixedLeftOffsetPixels ?? (source ? (source.leftPercent - 50) / 100 * TOPOLOGY_VIEWBOX_WIDTH : 0);
      const destinationX = destination?.fixedLeftOffsetPixels ?? (destination ? (destination.leftPercent - 50) / 100 * TOPOLOGY_VIEWBOX_WIDTH : sourceX);
      const progress = motion.progress * motion.progress * (3 - 2 * motion.progress);
      const offset = sourceX + (destinationX - sourceX) * progress;
      position.fixedLeftOffsetPixels = offset;
      position.leftPercent = 50 + offset / TOPOLOGY_VIEWBOX_WIDTH * 100;
    }
    const activeMove = snapshot.activeMoves.find((move) => move.ModuleName === robot.name);
    const transferring = activeMove && (PICK_MOVE_TYPES2.has(activeMove.MoveType) || PLACE_MOVE_TYPES.has(activeMove.MoveType) || activeMove.MoveType === SWAP_MOVE2);
    const target = robot.target || decisionTargetForRobot(robot, decision);
    const pairedLoadLock = (station2) => layout === "dual" && environment === "vacuum" && /^(LA|LB|LC|LD)$/i.test(station2) && Boolean(activeMove) && ["RobotSlotList", "RecvSlotList", "SendSlotList"].some((field) => listValue(activeMove?.[field]).length >= 2);
    const transferPosition = (station2) => pairedLoadLock(station2) ? robotTargetTopologyPosition(robot, "LA", modulePositions) : modulePositions.get(station2);
    const targetPosition = transferring ? transferPosition(target) : robotTargetTopologyPosition(robot, target, modulePositions);
    const targetAngle = targetPosition ? Math.atan2(
      targetPosition.topPixels - position.topPixels,
      targetPosition.leftPercent / 100 * TOPOLOGY_VIEWBOX_WIDTH - position.leftPercent / 100 * TOPOLOGY_VIEWBOX_WIDTH
    ) : -Math.PI / 2;
    let armAngle = targetAngle;
    if (robot.isPreTrans && robot.source) {
      const sourcePortal = robotLoadLockPortal(robot.name, robot.source, modulePositions, robot.environment);
      const sourcePosition = modulePositions.get(sourcePortal);
      if (sourcePosition) {
        const sourceAngle = Math.atan2(
          sourcePosition.topPixels - position.topPixels,
          sourcePosition.leftPercent / 100 * TOPOLOGY_VIEWBOX_WIDTH - position.leftPercent / 100 * TOPOLOGY_VIEWBOX_WIDTH
        );
        armAngle = interpolatedRobotAngle(sourceAngle, targetAngle, robot.preTransProgress);
      }
    }
    const angleDegrees = armAngle * 180 / Math.PI;
    const distance = targetPosition ? Math.hypot(
      targetPosition.topPixels - position.topPixels,
      (targetPosition.leftPercent - position.leftPercent) / 100 * TOPOLOGY_VIEWBOX_WIDTH
    ) : 0;
    const mechanism = renderParallelRobotArms(
      projection.animations.get(robot.name) ?? [],
      distance,
      (wafer) => `<span class="robot-held-wafer robot-held-wafer-0">${renderWaferToken(
        wafer,
        snapshot.waferOrigins[wafer] ?? "",
        0,
        robot.processedWafers.includes(wafer) || snapshot.modules.some((module2) => module2.processedWafers.includes(wafer))
      )}</span>`,
      escapeHtml2,
      (station2) => {
        const target2 = transferPosition(station2);
        if (!target2) return void 0;
        const dx = (target2.leftPercent - position.leftPercent) / 100 * TOPOLOGY_VIEWBOX_WIDTH;
        const dy = target2.topPixels - position.topPixels;
        const firstChamber = modulePositions.get(pairedLoadLock(station2) ? "LA" : `${station2}-1`);
        const secondChamber = modulePositions.get(pairedLoadLock(station2) ? "LB" : `${station2}-2`);
        const targetRadians = Math.atan2(dy, dx);
        const slotSpacing = firstChamber && secondChamber ? -(secondChamber.leftPercent - firstChamber.leftPercent) / 100 * TOPOLOGY_VIEWBOX_WIDTH * Math.sin(targetRadians) + (secondChamber.topPixels - firstChamber.topPixels) * Math.cos(targetRadians) : void 0;
        return { distance: Math.hypot(dx, dy), angle: targetRadians * 180 / Math.PI - angleDegrees, slotSpacing };
      },
      [...processChamberViews.map((item) => item.view), ...groups.loadLocks, ...groups.loadPorts, ...groups.auxiliaryModules].filter((module2) => module2.wafers.length > 0).flatMap((module2) => {
        const location = modulePositions.get(module2.name);
        if (!location) return [];
        const dx = (location.leftPercent - position.leftPercent) / 100 * TOPOLOGY_VIEWBOX_WIDTH;
        const dy = location.topPixels - position.topPixels;
        const type = module2.type.toLowerCase();
        const radius = type.includes("loadport") || type.includes("dummyport") ? TOPOLOGY_WAFER_OCCLUSION_RADII.port : type.includes("loadlock") ? TOPOLOGY_WAFER_OCCLUSION_RADII.lock : type.includes("cooler") ? TOPOLOGY_WAFER_OCCLUSION_RADII.cooler : isAlignerModule(module2.name, module2.type) ? TOPOLOGY_WAFER_OCCLUSION_RADII.aligner : TOPOLOGY_WAFER_OCCLUSION_RADII.process;
        return [{ x: dx * Math.cos(armAngle) + dy * Math.sin(armAngle), y: -dx * Math.sin(armAngle) + dy * Math.cos(armAngle), radius }];
      }),
      robot.name,
      environment === "atmosphere" ? "telescopic" : "articulated",
      layout === "dual" && environment === "vacuum"
    );
    const fixedLeft = position.fixedLeftOffsetPixels === void 0 ? "" : `;--fixed-left:calc(50% ${position.fixedLeftOffsetPixels < 0 ? "-" : "+"} ${Math.abs(position.fixedLeftOffsetPixels)}px)`;
    return `<div class="reference-robot-position" data-replay-kind="robot" data-replay-name="${escapeHtml2(robot.name)}" role="button" tabindex="0" aria-label="\u67E5\u770B ${escapeHtml2(robot.name)} \u4FE1\u606F" style="--robot-left:${position.leftPercent}%;--robot-top:${position.topPixels}px${fixedLeft}">${renderRobotHub(robot, snapshot.waferOrigins, environment, angleDegrees, mechanism)}</div>`;
  }).join("");
  const robotMarkup = renderRobotGroup(vacuumRobots, "vacuum") + renderRobotGroup(atmosphereRobots, "atmosphere");
  return `
    <section class="equipment-schematic" data-topology-layout="${layout}" aria-label="\u5B8C\u6574\u8BBE\u5907\u62D3\u6251\u56DE\u653E">
      <div class="schematic-canvas reference-grid-canvas" style="--topology-canvas-height:${canvasHeight}px">
        <div class="topology-status-legend" role="group" aria-label="\u56DE\u653E\u72B6\u6001\u56FE\u4F8B">
          <span><i class="topology-status-legend-processing"></i>\u52A0\u5DE5</span>
          <span><i class="topology-status-legend-pumping"></i>\u62BD\u6C14</span>
          <span><i class="topology-status-legend-venting"></i>\u5145\u6C14</span>
          <span><i class="topology-status-legend-cleaning"></i>\u6E05\u6D01</span>
          <span><i class="topology-status-legend-transfer"></i>\u4F20\u8F93</span>
          <span><i class="topology-status-legend-door"></i>\u95E8\u52A8\u4F5C</span>
        </div>
        ${machineAreaMarkup}
        ${machineFrameMarkup}
        ${atmosphereRobots.length ? `<div class="topology-atmosphere-rail" aria-label="\u5927\u6C14\u673A\u68B0\u624B\u8F68\u9053" style="top:${atmosphereFrame.centerTopPixels}px;width:${atmosphereFrame.widthPixels - TOPOLOGY_ATMOSPHERE_INTERIOR_INSET * 2}px"></div>` : ""}
        ${attachmentPointMarkup}
        ${moduleMarkup}
        ${robotMarkup}
      </div>
    </section>`;
}
function decisionSpaceSignature(decision) {
  const actionIds = decision.candidates.map((candidate) => candidate.actionId).filter(Boolean).sort();
  return JSON.stringify([decision.candidateCount, actionIds]);
}
function decisionBoundaryTimes(moves) {
  return [...new Set(
    moves.filter((move) => DECISION_COMPLETION_MOVE_TYPES.has(finiteNumber3(move.MoveType, -1))).map((move) => finiteNumber3(move.EndTime)).filter((time) => time >= 0)
  )].sort((left, right) => left - right);
}
function primitiveDecisionBoundaryTimes(moves) {
  return [...new Set(
    moves.filter((move) => PRIMITIVE_DECISION_COMPLETION_MOVE_TYPES.has(finiteNumber3(move.MoveType, -1))).map((move) => finiteNumber3(move.EndTime)).filter((time) => time >= 0)
  )].sort((left, right) => left - right);
}
function formatActionEndpoint(name, slot) {
  const trimmed = name.trim();
  if (!trimmed) return "";
  return slot > 0 ? `${trimmed}#${slot}` : trimmed;
}
function formatActionPath(action) {
  const kindLabels = { pick: "Pick", place: "Place", swap: "Swap" };
  const materialIds2 = action.materialIds.filter(Boolean).join(",");
  const kindLabel = kindLabels[action.kind];
  const prefix = materialIds2 ? `${kindLabel}(${materialIds2})` : kindLabel;
  const source = formatActionEndpoint(action.source, action.sourceSlot);
  const destination = formatActionEndpoint(action.destination, action.destinationSlot);
  const path = [source, destination].filter(Boolean).join(" \u2192 ");
  return path ? `${prefix} ${path}` : prefix;
}
function renderDecisionLens(decision, requestState = "idle", requestError = "", statusFilters = ALL_ACTION_DIAGNOSTIC_STATUSES) {
  if (!decision) {
    if (requestState === "loading") {
      return `
        <div class="decision-empty is-loading" role="status" aria-live="polite">
          <div class="visual-loader" aria-hidden="true"></div>
          <strong>\u6B63\u5728\u66F4\u65B0\u5F53\u524D\u52A8\u4F5C</strong>
          <p>\u6B63\u5728\u6309 Move \u72B6\u6001\u8C03\u7528\u7B97\u6CD5\u52A8\u4F5C\u63A5\u53E3\u3002</p>
        </div>`;
    }
    if (requestState === "error") {
      return `
        <div class="decision-empty is-error" role="alert">
          <strong>\u52A8\u4F5C\u63A5\u53E3\u8C03\u7528\u5931\u8D25</strong>
          <p>${escapeHtml2(requestError || "\u65E0\u6CD5\u83B7\u53D6\u5F53\u524D\u52A8\u4F5C\uFF0C\u8BF7\u68C0\u67E5\u670D\u52A1\u72B6\u6001\u3002")}</p>
        </div>`;
    }
    return `
      <div class="decision-empty">
        <strong>\u5F53\u524D\u52A8\u4F5C\u5361\u7247\u4E3A\u7A7A</strong>
        <p>\u5F53\u524D\u7B97\u6CD5\u672A\u63D0\u4F9B\u52A8\u4F5C\u63A5\u53E3\uFF0C\u6216\u56DE\u653E\u5230\u6B64\u65F6\u6CA1\u6709\u52A8\u4F5C\u3002</p>
      </div>`;
  }
  const statusLabels = {
    enabled: "\u4F7F\u80FD",
    "physical-blocked": "\u7269\u7406\u62E6\u622A",
    "deadlock-blocked": "\u6B7B\u9501\u89C4\u5219\u62E6\u622A"
  };
  const visibleActions = decision.actionDiagnostics.filter((action) => statusFilters.includes(action.status));
  const cards = visibleActions.map((action) => {
    const reason = action.reason || statusLabels[action.status];
    const duplicate = action.duplicateCount > 0 ? `<small>\u53E6 ${action.duplicateCount} \u7247\u76F8\u540C</small>` : "";
    return `
      <li class="decision-candidate action-card action-status-${action.status}" tabindex="0" aria-label="${escapeHtml2(`${formatActionPath(action)}\uFF0C${statusLabels[action.status]}`)}">
        <strong class="action-card-path">${escapeHtml2(formatActionPath(action))}</strong>
        ${duplicate}
        <span class="action-status-tooltip" role="tooltip">${escapeHtml2(reason)}</span>
      </li>`;
  }).join("");
  const counts = decision.actionCounts;
  const provider = decision.actionDiagnosticsSource === "algorithm" ? `\u7B97\u6CD5\u63A5\u53E3 \xB7 ${decision.actionDiagnosticsProvider || "\u672A\u547D\u540D\u5B9E\u73B0"}` : "\u7B97\u6CD5\u672A\u63D0\u4F9B\u52A8\u4F5C\u63A5\u53E3";
  return `
    <section class="decision-candidate-section" aria-label="\u5F53\u524D\u5408\u6CD5\u52A8\u4F5C">
      <p class="action-count-summary">\u4F7F\u80FD ${counts.enabled} \xB7 \u7269\u7406\u62E6\u622A ${counts["physical-blocked"]} \xB7 \u6B7B\u9501\u62E6\u622A ${counts["deadlock-blocked"]}</p>
      ${cards ? `<ul>${cards}</ul>` : '<p class="decision-alternative-empty">\u5F53\u524D\u7B5B\u9009\u6761\u4EF6\u4E0B\u6CA1\u6709\u52A8\u4F5C</p>'}
    </section>`;
}
function formatPercent(value) {
  return `${(Math.max(0, value) * 100).toFixed(1)}%`;
}
function renderCategoryBars(resource, windowDuration) {
  return ACTIVITY_CATEGORIES.map((category) => {
    const duration = resource.categoryTimes[category];
    if (duration <= PERFORMANCE_DISPLAY_TOLERANCE || windowDuration <= PERFORMANCE_DISPLAY_TOLERANCE) return "";
    const width = Math.min(duration / windowDuration * 100, 100);
    return `<span class="category-${category}" style="width:${width.toFixed(3)}%" title="${ACTIVITY_CATEGORY_LABELS[category]} ${formatSeconds(duration)} s"></span>`;
  }).join("");
}
function groupedBottleneckResources(performance2) {
  const resources = performance2.resources;
  const byName = new Map(resources.map((resource) => [resource.name, resource]));
  const assigned = /* @__PURE__ */ new Set();
  const memberGroups = [];
  const addGroup = (members) => {
    const uniqueMembers = members.filter((member) => !assigned.has(member.name));
    if (!uniqueMembers.length) return;
    uniqueMembers.forEach((member) => assigned.add(member.name));
    memberGroups.push(uniqueMembers);
  };
  for (const candidate of performance2.bottleneckCandidates) {
    if (candidate.kind !== "process-group") continue;
    addGroup(candidate.resourceNames.map((name) => byName.get(name)).filter((resource) => Boolean(resource)));
  }
  const remainingProcess = resources.filter((resource) => resource.kind === "process" && !assigned.has(resource.name));
  addGroup(remainingProcess);
  addGroup(resources.filter((resource) => resource.kind === "loadlock" && resource.busyTime > PERFORMANCE_DISPLAY_TOLERANCE));
  addGroup(resources.filter((resource) => resource.kind === "loadport" && resource.busyTime > PERFORMANCE_DISPLAY_TOLERANCE));
  for (const resource of resources.filter((resource2) => resource2.kind === "robot" || resource2.kind === "auxiliary")) addGroup([resource]);
  const sameMembers = (candidate, names) => candidate.resourceNames.length === names.length && candidate.resourceNames.every((name) => names.includes(name));
  return memberGroups.map((members) => {
    const memberNames = members.map((member) => member.name).sort((left, right) => left.localeCompare(right, void 0, { numeric: true, sensitivity: "base" }));
    const memberCount = members.length;
    const categoryTimes = Object.fromEntries(ACTIVITY_CATEGORIES.map((category) => [
      category,
      members.reduce((sum, member) => sum + member.categoryTimes[category], 0) / memberCount
    ]));
    return {
      name: memberNames.join(" / "),
      memberNames,
      kind: members[0].kind,
      utilization: members.reduce((sum, member) => sum + member.utilization, 0) / memberCount,
      busyTime: members.reduce((sum, member) => sum + member.busyTime, 0) / memberCount,
      categoryTimes,
      candidate: performance2.bottleneckCandidates.find((candidate) => sameMembers(candidate, memberNames)) ?? null
    };
  }).filter((group) => group.busyTime > PERFORMANCE_DISPLAY_TOLERANCE).sort((left, right) => right.utilization - left.utilization || left.name.localeCompare(right.name, void 0, { numeric: true, sensitivity: "base" })).slice(0, 4);
}
function renderBottleneckAnalysis(performance2) {
  const { window: window2 } = performance2;
  const displayedResources = groupedBottleneckResources(performance2).slice(0, 3);
  const resourceRows = (items) => items.map((resource, index) => {
    const candidate = resource.candidate;
    const evidenceScore = candidate ? Math.round(candidate.score * 100) : null;
    return `
      <li class="resource-utilization-row">
        <div class="resource-utilization-summary">
          <div class="resource-utilization-name">
            <span>${index + 1}</span>
            <div><strong>${escapeHtml2(resource.name)}</strong></div>
          </div>
          <strong class="resource-utilization-percent">${formatPercent(resource.utilization)}</strong>
          <div class="utilization-track" aria-label="${escapeHtml2(resource.name)} \u5360\u7528\u7387 ${formatPercent(resource.utilization)}">${renderCategoryBars(resource, window2.duration)}</div>
          <div class="resource-evidence-score" aria-label="\u74F6\u9888\u8BC1\u636E\u5F97\u5206 ${evidenceScore ?? "\u65E0\u5019\u9009\u5206\u6570"}"><strong>${evidenceScore ?? "\u2014"}</strong></div>
        </div>
      </li>`;
  }).join("");
  const legend = ACTIVITY_CATEGORIES.map((category) => `<span><i class="performance-swatch category-${category}"></i>${ACTIVITY_CATEGORY_LABELS[category]}</span>`).join("");
  return `
    <header class="analysis-section-head bottleneck-analysis-head">
      <div class="analysis-section-title"><strong>\u74F6\u9888\u5206\u6790</strong></div>
      <div class="bottleneck-analysis-actions">
        <label class="bottleneck-window-control"><span class="visually-hidden">\u7EDF\u8BA1\u53E3\u5F84</span><div class="bottleneck-window-slot"></div></label>
        <button class="analysis-secondary-button bottleneck-analysis-help" id="bottleneckAnalysisHelpButton" type="button" aria-haspopup="dialog" aria-controls="bottleneckAnalysisHelpDialog"><span aria-hidden="true">\u24D8</span> \u8BF4\u660E</button>
      </div>
    </header>
    <ol class="resource-utilization-list">
      ${resourceRows(displayedResources)}
    </ol>
    <div class="performance-legend" aria-label="\u5360\u7528\u7EC4\u6210\u56FE\u4F8B">${legend}</div>
  `;
}
function renderResidenceMetricChart(samples, kind) {
  const definitions = {
    system: { title: "\u7CFB\u7EDF\u9A7B\u7559\u65F6\u95F4", label: "\u7CFB\u7EDF\u9A7B\u7559", value: (sample) => sample.duration },
    chamber: { title: "\u8154\u5BA4\u9A7B\u7559\u65F6\u95F4", label: "\u8154\u5BA4\u9A7B\u7559", value: (sample) => sample.chamberDwellSeconds ?? 0 },
    robot: { title: "\u673A\u5668\u624B\u9A7B\u7559\u65F6\u95F4", label: "\u673A\u5668\u624B\u9A7B\u7559", value: (sample) => sample.robotDwellSeconds ?? 0 }
  };
  const metric = definitions[kind];
  const values4 = samples.map(metric.value);
  const meanSeconds = values4.reduce((sum, value) => sum + value, 0) / values4.length;
  const maximumSeconds = Math.max(...values4, 1);
  const plotHeight = 150;
  const scaleMaximum = maximumSeconds * 1.08;
  const meanHeight = Math.min(meanSeconds / scaleMaximum * plotHeight, plotHeight);
  const bars = samples.map((sample) => {
    const seconds2 = metric.value(sample);
    const height = Math.max(seconds2 / scaleMaximum * plotHeight, 2);
    const wafer = escapeHtml2(String(sample.wafer));
    const duration = formatSeconds(seconds2);
    return `
      <li class="residence-metric-bar-item" role="img" aria-label="\u6676\u5706 ${wafer}\uFF0C${metric.label} ${duration} \u79D2">
        <strong>${duration}</strong>
        <span class="residence-metric-bar residence-bar-${kind}"><i style="height:${height.toFixed(2)}px"></i></span>
        <small>${wafer}</small>
      </li>`;
  }).join("");
  return `
    <div class="residence-metric-chart residence-metric-${kind}" data-residence-metric-chart="${kind}"${kind === "system" ? "" : " hidden"}>
      <div class="residence-metric-scroll" tabindex="0" aria-label="\u9010\u7247\u6676\u5706${metric.title}\u67F1\u72B6\u56FE\uFF0C\u53EF\u6A2A\u5411\u6EDA\u52A8">
        <div class="residence-metric-plot">
          <div class="residence-metric-mean-line" style="bottom:${(26 + meanHeight).toFixed(2)}px"><span>\u5E73\u5747 ${formatSeconds(meanSeconds)} s</span></div>
          <ol class="residence-metric-bars">${bars}</ol>
        </div>
      </div>
    </div>`;
}
function renderWaferResidenceChart(performance2) {
  const samples = performance2.waferSystemResidenceTimes ?? [];
  const helpButton = `<button class="analysis-secondary-button residence-analysis-help" id="residenceAnalysisHelpButton" type="button" aria-haspopup="dialog" aria-controls="residenceAnalysisHelpDialog"><span aria-hidden="true">\u24D8</span> \u8BF4\u660E</button>`;
  if (!samples.length) {
    return `
      <header class="analysis-section-head residence-chart-head"><div class="analysis-section-title"><strong>\u9A7B\u7559\u65F6\u95F4\u5206\u6790</strong></div>${helpButton}</header>
      <div class="analysis-empty-state"><strong>\u6682\u65E0\u9A7B\u7559\u6570\u636E</strong><span>\u5F53\u524D\u7ED3\u679C\u4E2D\u6CA1\u6709\u5B8C\u6210\u5F80\u8FD4 LoadPort \u7684\u6676\u5706\u3002</span></div>`;
  }
  const systemValues = samples.map((sample) => sample.duration);
  const chamberValues = samples.map((sample) => sample.chamberDwellSeconds ?? 0);
  const robotValues = samples.map((sample) => sample.robotDwellSeconds ?? 0);
  const metricSummary = (values4, label) => {
    const mean = values4.reduce((sum, value) => sum + value, 0) / values4.length;
    const deviation = Math.sqrt(values4.reduce((sum, value) => sum + (value - mean) ** 2, 0) / values4.length);
    const upperControlLimit = mean + deviation * 2;
    const abnormalCount = values4.filter((value) => value > upperControlLimit).length;
    return `<span><small>\u5E73\u5747</small><b>${formatSeconds(mean)}</b><em>s</em></span><span><small>\u6700\u5927</small><b>${formatSeconds(Math.max(...values4))}</b><em>s</em></span><span class="${abnormalCount ? "is-warning" : ""}"><small>\u504F\u9AD8\u6BD4\u4F8B</small><b>${(abnormalCount / values4.length * 100).toFixed(1)}</b><em>%</em></span><span><small>\u6837\u672C</small><b>${values4.length}</b><em>\u7247</em></span><span class="visually-hidden">${label}</span>`;
  };
  const summary = (kind, content) => `<div class="analysis-compact-stats residence-chart-summary" data-residence-summary="${kind}"${kind === "system" ? "" : " hidden"}>${content}</div>`;
  return `
    <header class="analysis-section-head residence-chart-head">
      <div class="analysis-section-title"><strong>\u9A7B\u7559\u65F6\u95F4\u5206\u6790</strong></div>
      <label class="analysis-filter residence-metric-control"><select id="residenceMetricSelect" aria-label="\u9009\u62E9\u9A7B\u7559\u65F6\u95F4\u56FE\u8868">
        <option value="system">\u7CFB\u7EDF\u9A7B\u7559\u65F6\u95F4</option>
        <option value="chamber">\u8154\u5BA4\u9A7B\u7559\u65F6\u95F4</option>
        <option value="robot">\u673A\u5668\u624B\u9A7B\u7559\u65F6\u95F4</option>
      </select></label>
      ${summary("system", metricSummary(systemValues, "\u7CFB\u7EDF\u9A7B\u7559"))}
      ${summary("chamber", metricSummary(chamberValues, "\u8154\u5BA4\u9A7B\u7559"))}
      ${summary("robot", metricSummary(robotValues, "\u673A\u5668\u624B\u9A7B\u7559"))}
      ${helpButton}
    </header>
    <div class="residence-chart-body">
      ${renderResidenceMetricChart(samples, "system")}
      ${renderResidenceMetricChart(samples, "chamber")}
      ${renderResidenceMetricChart(samples, "robot")}
    </div>`;
}
function filterThroughputPoints(points, range) {
  if (!points.length || range === "all") return points;
  const [kind, rawAmount] = range.split(":");
  const amount = Number(rawAmount);
  if (!Number.isFinite(amount) || amount <= 0) return points;
  if (kind === "wafer") return points.slice(-Math.floor(amount));
  if (kind === "time") {
    const cutoff = points[points.length - 1].completedAt - amount;
    const filtered = points.filter((point) => point.completedAt >= cutoff);
    return filtered.length ? filtered : points.slice(-1);
  }
  return points;
}
var MAXIMUM_THROUGHPUT_DRAW_POINTS = 72;
var MAXIMUM_THROUGHPUT_VALUE_LABELS = 12;
function simplifyThroughputPoints(points) {
  if (points.length <= MAXIMUM_THROUGHPUT_DRAW_POINTS) return points;
  const interior = points.slice(1, -1);
  const bucketCount = Math.max(1, Math.floor((MAXIMUM_THROUGHPUT_DRAW_POINTS - 2) / 2));
  const selected = [points[0]];
  for (let bucket = 0; bucket < bucketCount; bucket += 1) {
    const start = Math.floor(bucket * interior.length / bucketCount);
    const end = Math.max(start + 1, Math.floor((bucket + 1) * interior.length / bucketCount));
    const rows = interior.slice(start, end).map((point, index) => ({ point, index: start + index }));
    const minimum = rows.reduce((best, row) => row.point.throughputPerHour < best.point.throughputPerHour ? row : best);
    const maximum = rows.reduce((best, row) => row.point.throughputPerHour > best.point.throughputPerHour ? row : best);
    [minimum, maximum].sort((left, right) => left.index - right.index).forEach((row) => {
      if (selected[selected.length - 1] !== row.point) selected.push(row.point);
    });
  }
  selected.push(points[points.length - 1]);
  return selected;
}
function renderThroughputSvg(points, title, chartWidth = 760) {
  if (!points.length) return '<div class="analysis-empty-state">\u5F53\u524D\u65F6\u523B\u6837\u672C\u4E0D\u8DB3</div>';
  const width = Math.max(240, chartWidth);
  const height = 174;
  const left = 12;
  const right = 12;
  const top = 12;
  const bottom = 12;
  const usableWidth = width - left - right;
  const usableHeight = height - top - bottom;
  const allValues = points.map((point) => Math.max(0, Number(point.throughputPerHour) || 0));
  const mean = allValues.reduce((sum, value) => sum + value, 0) / allValues.length;
  const displayPoints = simplifyThroughputPoints(points);
  const values4 = displayPoints.map((point) => Math.max(0, Number(point.throughputPerHour) || 0));
  const observedMinimum = Math.min(...values4);
  const observedMaximum = Math.max(...values4);
  const spread = Math.max(observedMaximum - observedMinimum, Math.max(mean * 0.04, 1));
  const padding = Math.max(1, spread * 0.18);
  const step = spread > 20 ? 5 : spread > 8 ? 2 : 1;
  const minimum = Math.max(0, Math.floor((observedMinimum - padding) / step) * step);
  const maximum = Math.max(minimum + step * 3, Math.ceil((observedMaximum + padding) / step) * step);
  const yRange = maximum - minimum;
  const firstIndex = displayPoints[0].completedWaferIndex;
  const lastIndex = displayPoints[displayPoints.length - 1].completedWaferIndex;
  const indexRange = Math.max(1, lastIndex - firstIndex);
  const coordinates = displayPoints.map((point, index) => ({
    x: left + (point.completedWaferIndex - firstIndex) / indexRange * usableWidth,
    y: top + (1 - (values4[index] - minimum) / yRange) * usableHeight
  }));
  const linePath = coordinates.length === 1 ? `M ${coordinates[0].x.toFixed(2)} ${coordinates[0].y.toFixed(2)}` : coordinates.reduce((path, point, index) => {
    if (index === 0) return `M ${point.x.toFixed(2)} ${point.y.toFixed(2)}`;
    return `${path} L ${point.x.toFixed(2)} ${point.y.toFixed(2)}`;
  }, "");
  const latest = displayPoints[displayPoints.length - 1];
  const yForValue = (value) => top + (1 - (value - minimum) / yRange) * usableHeight;
  const meanY = yForValue(mean);
  const labelCapacity = Math.min(MAXIMUM_THROUGHPUT_VALUE_LABELS, Math.max(3, Math.floor(width / 60)));
  const labelStride = Math.max(1, Math.ceil(displayPoints.length / labelCapacity));
  const pointTargets = displayPoints.map((point, index) => {
    const coordinate = coordinates[index];
    const value = values4[index];
    const previousValue = values4[index - 1] ?? value;
    const nextValue = values4[index + 1] ?? value;
    const isLocalMinimum = index > 0 && index < values4.length - 1 && value <= previousValue && value <= nextValue;
    const labelY = isLocalMinimum ? Math.min(top + usableHeight - 4, coordinate.y + 17) : Math.max(top + 10, coordinate.y - 9);
    const labelClass = isLocalMinimum ? "throughput-chart-value is-below" : "throughput-chart-value";
    const showLabel = index === 0 || index === displayPoints.length - 1 || index % labelStride === 0;
    return `${showLabel ? `<text class="${labelClass}" x="${coordinate.x.toFixed(2)}" y="${labelY.toFixed(2)}" text-anchor="middle">${value.toFixed(1)}</text>` : ""}<circle class="throughput-chart-point" cx="${coordinate.x.toFixed(2)}" cy="${coordinate.y.toFixed(2)}" r="${displayPoints.length > 36 ? "1.8" : "2.6"}"/>`;
  }).join("");
  return `
        <svg class="throughput-chart-svg" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="${title}\uFF0C\u6700\u65B0\u4E3A\u7B2C ${latest.completedWaferIndex} \u7247\uFF0C\u6BCF\u5C0F\u65F6 ${latest.throughputPerHour.toFixed(1)} \u7247">
          <g class="throughput-control-lines">
            <line class="throughput-mean-line" x1="${left}" y1="${meanY.toFixed(2)}" x2="${width - right}" y2="${meanY.toFixed(2)}"/>
          </g>
          <path class="throughput-chart-line" d="${linePath}"/>
          ${pointTargets}
          <circle class="throughput-chart-latest" cx="${coordinates[coordinates.length - 1].x.toFixed(2)}" cy="${coordinates[coordinates.length - 1].y.toFixed(2)}" r="4"/>
        </svg>`;
}
function renderThroughputLine(points, chartKey, title, visible, initialRange = "wafer:30") {
  const serializedPoints = escapeHtml2(JSON.stringify(points));
  const visiblePoints = filterThroughputPoints(points, initialRange);
  return `
    <div class="throughput-chart" data-throughput-chart="${chartKey}" data-throughput-title="${escapeHtml2(title)}" data-throughput-points="${serializedPoints}"${visible ? "" : " hidden"}>
      <div class="throughput-chart-scroll" tabindex="0" aria-label="${escapeHtml2(title)}\uFF0C\u9010\u70B9\u5C55\u793A\u4EA7\u80FD\u6570\u503C">
        <div class="throughput-chart-canvas">${renderThroughputSvg(visiblePoints, title)}</div>
      </div>
    </div>`;
}
function updateThroughputChartRange(chart, range) {
  const rawPoints = chart.dataset.throughputPoints;
  const chartKey = chart.dataset.throughputChart ?? "throughput";
  const title = chart.dataset.throughputTitle ?? "\u4EA7\u80FD\u66F2\u7EBF";
  if (!rawPoints) return;
  const points = filterThroughputPoints(JSON.parse(rawPoints), range);
  const canvas = chart.querySelector(".throughput-chart-canvas");
  if (!canvas || !points.length) return;
  canvas.innerHTML = renderThroughputSvg(points, title, canvas.clientWidth || 760);
}
function renderThroughputChart(performance2) {
  const timeline = performance2.throughputTimeline;
  const helpButton = `<button class="analysis-secondary-button throughput-analysis-help" id="throughputAnalysisHelpButton" type="button" aria-haspopup="dialog" aria-controls="throughputAnalysisHelpDialog"><span aria-hidden="true">\u24D8</span> \u8BF4\u660E</button>`;
  if (!timeline?.cumulative?.length) {
    return `
      <header class="analysis-section-head throughput-chart-head"><div class="analysis-section-title"><strong>\u4EA7\u80FD\u5206\u6790</strong></div>${helpButton}</header>
      <div class="analysis-empty-state"><strong>\u6682\u65E0\u751F\u4EA7\u6570\u636E</strong><span>\u8BF7\u7B49\u5F85\u65B0\u7684\u6676\u5706\u5B8C\u6210\u540E\u67E5\u770B\u5206\u6790\u7ED3\u679C\u3002</span></div>`;
  }
  const cumulative = timeline.cumulative;
  const minimumWindow = timeline.rollingWindowMinimum;
  const maximumWindow = timeline.rollingWindowMaximum;
  const defaultWindow = Math.min(Math.max(5, minimumWindow), maximumWindow);
  const windowOptions = Array.from(
    { length: maximumWindow - minimumWindow + 1 },
    (_, index) => minimumWindow + index
  );
  const lastCumulative = cumulative[cumulative.length - 1];
  const summary = (chartKey, content, visible) => `<div class="analysis-compact-stats throughput-chart-summary" data-throughput-summary="${chartKey}"${visible ? "" : " hidden"}>${content}</div>`;
  const rollingContent = windowOptions.map((windowSize) => {
    const points = timeline.rollingByWindow[String(windowSize)] ?? [];
    const latest = points[points.length - 1];
    const average = points.length ? points.reduce((sum, point) => sum + point.throughputPerHour, 0) / points.length : 0;
    return summary(
      `rolling-${windowSize}`,
      latest ? `<span><small>\u6700\u65B0</small><b>${latest.throughputPerHour.toFixed(1)}</b><em>\u7247/h</em></span><span><small>\u5E73\u5747</small><b>${average.toFixed(1)}</b><em>\u7247/h</em></span>` : `<span class="is-muted"><small>\u6837\u672C\u72B6\u6001</small><b>\u4E0D\u8DB3</b><em>\u81F3\u5C11 ${windowSize + 1} \u7247</em></span>`,
      windowSize === defaultWindow
    );
  }).join("");
  const rollingCharts = windowOptions.map((windowSize) => {
    const points = timeline.rollingByWindow[String(windowSize)] ?? [];
    const chartKey = `rolling-${windowSize}`;
    return points.length ? renderThroughputLine(points, chartKey, `${windowSize} \u7247\u6ED1\u52A8\u7A97\u53E3\u4EA7\u80FD\u66F2\u7EBF`, windowSize === defaultWindow) : `<div class="throughput-chart-empty" data-throughput-chart="${chartKey}" hidden>\u5C1A\u672A\u5F62\u6210\u5B8C\u6574 ${windowSize} \u7247\u6ED1\u52A8\u7A97\u53E3\u3002</div>`;
  }).join("");
  const cumulativeAverage = cumulative.reduce((sum, point) => sum + point.throughputPerHour, 0) / cumulative.length;
  return `
    <header class="analysis-section-head throughput-chart-head">
      <div class="analysis-section-title"><strong>\u4EA7\u80FD\u5206\u6790</strong></div>
      <div class="analysis-filter-group">
      <label class="analysis-filter throughput-metric-control"><select id="throughputMetricSelect" aria-label="\u9009\u62E9\u4EA7\u80FD\u53E3\u5F84">
        <option value="cumulative">\u7D2F\u8BA1\u4EA7\u80FD\uFF08\u4ECE 0 \u5F00\u59CB\uFF09</option>
        <option value="rolling" selected>\u6ED1\u52A8\u7A97\u53E3</option>
      </select></label>
      <label class="analysis-filter throughput-window-control" data-throughput-window-control><select id="throughputWindowSize" aria-label="\u6ED1\u52A8\u7A97\u53E3\u5927\u5C0F">${windowOptions.map((windowSize) => `<option value="${windowSize}"${windowSize === defaultWindow ? " selected" : ""}>${windowSize} \u7247</option>`).join("")}</select></label>
      <label class="analysis-filter throughput-range-control"><select id="throughputRangeSelect" aria-label="\u9009\u62E9\u4EA7\u80FD\u56FE\u663E\u793A\u8303\u56F4"><option value="wafer:30" selected>\u6700\u8FD1 30 \u7247</option><option value="wafer:60">\u6700\u8FD1 60 \u7247</option><option value="wafer:120">\u6700\u8FD1 120 \u7247</option><option value="time:600">\u6700\u8FD1 10 \u5206\u949F</option><option value="time:1800">\u6700\u8FD1 30 \u5206\u949F</option><option value="all">\u5168\u90E8</option></select></label>
      </div>
      ${summary("cumulative", `<span><small>\u6700\u65B0</small><b>${lastCumulative.throughputPerHour.toFixed(1)}</b><em>\u7247/h</em></span><span><small>\u5E73\u5747</small><b>${cumulativeAverage.toFixed(1)}</b><em>\u7247/h</em></span><span><small>\u65F6\u523B</small><b>${formatSeconds(lastCumulative.completedAt)}</b><em>s</em></span>`, false)}
      ${rollingContent}
      ${helpButton}
    </header>
    <div class="throughput-chart-body">
      <div class="analysis-chart-legend" aria-label="\u4EA7\u80FD\u56FE\u56FE\u4F8B"><span><i class="legend-current"></i>\u5F53\u524D\u4EA7\u80FD</span><span><i class="legend-average"></i>\u663E\u793A\u8303\u56F4\u5E73\u5747</span></div>
      ${renderThroughputLine(cumulative, "cumulative", "\u7D2F\u8BA1\u4EA7\u80FD\u66F2\u7EBF", false)}
      ${rollingCharts}
    </div>`;
}
function renderSchedulePerformance(performance2) {
  const loadLockEfficiency = performance2.loadLockEfficiency ?? {
    cycleCount: 0,
    waferCycleCount: 0,
    wafersPerCycle: 0,
    fullLoadCycleCount: 0,
    emptyLoadCycleCount: 0,
    fullLoadCycleRatio: 0,
    emptyLoadCycleRatio: 0
  };
  const kpiCard = (label, value, unit, detail, cardClass = "") => `
    <article class="performance-kpi-card ${cardClass}">
      <div class="performance-kpi-label">
        <span>${label}</span>
        <span class="performance-kpi-help" tabindex="0" aria-label="${escapeHtml2(detail)}">
          <i aria-hidden="true">i</i><span class="performance-kpi-tooltip" role="tooltip">${detail}</span>
        </span>
      </div>
      <div class="performance-kpi-value"><strong>${value}</strong>${unit ? `<small>${unit}</small>` : ""}</div>
    </article>`;
  const primaryBottleneck = performance2.primaryBottleneck;
  const bottleneckUtilization = primaryBottleneck?.utilization ?? performance2.bottleneck?.utilization ?? null;
  const bottleneckDetail = bottleneckUtilization !== null ? "\u5F53\u524D\u7EDF\u8BA1\u7A97\u53E3\u5185\u6700\u9AD8\u7684\u8D44\u6E90\u5229\u7528\u7387" : "\u5F53\u524D\u7EDF\u8BA1\u7A97\u53E3\u5185\u672A\u5F62\u6210\u660E\u786E\u74F6\u9888";
  return `
    <section class="result-card overview-card">
      <div class="performance-summary">
        ${kpiCard("\u4EA7\u80FD", performance2.throughputPerHour > 0 ? performance2.throughputPerHour.toFixed(1) : "\u2014", performance2.throughputPerHour > 0 ? "\u7247/h" : "", performance2.throughputSampleCount ? `\u5C45\u4E2D ${performance2.throughputSampleCount} \u7247\u7A33\u6001\u6837\u672C` : escapeHtml2(performance2.throughputReason || "\u6837\u672C\u4E0D\u8DB3\uFF0C\u5B8C\u5DE5\u7247\u6570\u5FC5\u987B\u5927\u4E8E 150"), "is-primary")}
        ${kpiCard("\u5E73\u5747\u91CD\u7B97\u65F6\u95F4", Number.isFinite(performance2.averageRecomputeTimeMs) ? Number(performance2.averageRecomputeTimeMs).toFixed(1) : "\u2014", Number.isFinite(performance2.averageRecomputeTimeMs) ? "ms" : "", performance2.recomputeCount ? `CPU Time / ${performance2.recomputeCount} \u6B21\u91CD\u7B97` : "\u6CA1\u6709\u91CD\u7B97\u8F6E\u6B21")}
        ${kpiCard("\u74F6\u9888\u5229\u7528\u7387", bottleneckUtilization !== null ? formatPercent(bottleneckUtilization) : "\u2014", "", bottleneckDetail)}
        ${kpiCard("LoadLock \u5229\u7528\u6548\u7387", loadLockEfficiency.cycleCount ? loadLockEfficiency.wafersPerCycle.toFixed(2) : "\u2014", loadLockEfficiency.cycleCount ? "\u7247/\u5468\u671F" : "", loadLockEfficiency.cycleCount ? `${loadLockEfficiency.cycleCount} \u4E2A\u5B8C\u6574\u5468\u671F \xB7 \u6EE1\u8F7D ${formatPercent(loadLockEfficiency.fullLoadCycleRatio)} \xB7 \u7A7A\u8F7D ${formatPercent(loadLockEfficiency.emptyLoadCycleRatio)}` : "\u6CA1\u6709\u5B8C\u6574\u7684\u62BD\u6C14\u2014\u5145\u6C14\u5468\u671F")}
        ${kpiCard("\u8D44\u6E90\u4E0A\u754C\u8FBE\u6210\u7387", performance2.resourceCapacity?.attainmentRatio != null ? `${formatPercent(performance2.resourceCapacity.attainmentRatio)}${performance2.resourceCapacity.status === "window-exceeds-bound" ? " \xB7 \u7A97\u53E3\u8D85\u754C" : ""}` : "\u2014", "", escapeHtml2(resourceCapacityDetail(performance2)))}
      </div>
    </section>

    <section class="analysis-window throughput-analysis-card" data-analysis-window="throughput">
      ${renderThroughputChart(performance2)}
    </section>

    <section class="analysis-window bottleneck-analysis-card" data-analysis-window="bottleneck">
      ${renderBottleneckAnalysis(performance2)}
    </section>

    <section class="analysis-window wafer-residence-card" data-analysis-window="residence">
      ${renderWaferResidenceChart(performance2)}
    </section>

    `;
}
var VisualizationWorkspace = class {
  root;
  elements;
  photography;
  device = null;
  analysisRoutes = [];
  analysisRounds = [];
  moves = [];
  loadPortReplenishments = [];
  replayPlan = null;
  replayUpdates = [];
  replayGenerations = [];
  relatedObjectFilter = null;
  objectInspector;
  replaySourceRevision = 0;
  replaySourceLoading = false;
  replayRequests = new AbortController();
  actionsEnabled = false;
  waferProgressEnabled = false;
  actionStatusFilters = [...ALL_ACTION_DIAGNOSTIC_STATUSES];
  liveDecision = null;
  liveDecisionKey = "";
  primitiveDecisionBoundaries = [];
  replayDecisionCache = /* @__PURE__ */ new Map();
  pendingReplayDecisionKeys = /* @__PURE__ */ new Set();
  replayDecisionErrorKey = "";
  replayDecisionErrorMessage = "";
  replayDecisionRequestVersion = 0;
  sourceName = "";
  analysisResultId = "";
  analysis = null;
  cpuTimeMs = null;
  recomputeCount = 0;
  bottleneckSummary = null;
  /** 新结果或清空操作会让之前的文件读取和 HTTP 响应失效。 */
  analysisRequestVersion = 0;
  /** 同一输入版本的展开操作共用一个分析请求。 */
  pendingAnalysisVersion = null;
  time = 0;
  playing = false;
  liveSolving = false;
  playbackSpeed = DEFAULT_PLAYBACK_SPEED;
  performanceWindowMode = "steady";
  animationFrame = 0;
  previousFrameTime = 0;
  previousRenderTime = 0;
  /** 绑定页面事件并初始化空状态。 */
  constructor(root) {
    this.root = root;
    this.elements = collectElements(root);
    const objectPanel = root.getElementById("visualReplayObjectDetails");
    if (!objectPanel) throw new Error("\u7F3A\u5C11\u56DE\u653E\u5BF9\u8C61\u4FE1\u606F\u5BB9\u5668");
    this.objectInspector = new ReplayObjectInspectorController({
      root: this.elements.topologyPlayback,
      panel: objectPanel,
      onSeek: (time) => {
        this.pause();
        this.seekTo(time);
      },
      onFilter: (selection) => {
        this.relatedObjectFilter = selection;
        if (selection) {
          this.actionsEnabled = true;
          const queryToggle = root.getElementById("visualActionsEnabled");
          if (queryToggle) queryToggle.checked = true;
          const dock = root.querySelector(".replay-inspector-dock");
          if (dock) setReplayInspectorExpanded(dock, true);
        }
        this.render();
      }
    });
    this.photography = mountTopologyPhotography(
      root,
      (startTime) => this.createPhotographySession(startTime),
      () => this.pause(),
      () => ({ currentTime: this.time, endTime: finiteNumber3(this.elements.range.max) })
    );
    const selectedFilters = this.elements.actionStatusFilters.filter((item) => item.checked).map((item) => item.value);
    if (selectedFilters.length) this.actionStatusFilters = selectedFilters;
    this.bindEvents();
    const inspectorDock = root.querySelector(".replay-inspector-dock");
    if (inspectorDock) mountReplayInspectorDock(inspectorDock);
    this.updatePlayButton();
    this.setTopologyVisible(false);
  }
  /** 按设备类型设置原始画布尺寸，固定 100% 比例；外层负责居中与页面滚动。 */
  configureTopologyCanvas() {
    const canvas = this.elements.stage.closest(".topology-unified-canvas");
    if (!canvas) return;
    const slotOverviewWidth = 180;
    const compactMachineWidth = 700;
    const layout = this.elements.stage.querySelector(".equipment-schematic")?.dataset.topologyLayout;
    const machineWidth = layout === "dual" ? TOPOLOGY_VIEWBOX_WIDTH : compactMachineWidth;
    const fullCanvasWidth = slotOverviewWidth + machineWidth;
    canvas.style.width = `${fullCanvasWidth}px`;
    canvas.style.gridTemplateColumns = `${slotOverviewWidth}px ${machineWidth}px`;
  }
  /** 更新当前设备拓扑；已有 MoveList 会立即按新拓扑重绘。 */
  setDevice(device) {
    this.photography.cancel();
    this.device = device ? structuredClone(device) : null;
    if (this.moves.length) {
      this.render();
      void this.renderPerformance();
    }
  }
  /** 加载内部调用或测试夹具提供的 MoveList 文件；页面文件入口不调用此方法。 */
  async loadFile(file) {
    const sourceRevision = ++this.replaySourceRevision;
    this.analysisRequestVersion += 1;
    this.replaySourceLoading = true;
    try {
      const source = await file.text();
      if (sourceRevision !== this.replaySourceRevision) return;
      const payload = JSON.parse(source);
      await this.loadMoves(
        normalizeMovePayload(payload),
        normalizeDecisionTrace(payload),
        normalizeLoadPortReplenishments(payload),
        file.name,
        "",
        null,
        0
      );
    } finally {
      if (sourceRevision === this.replaySourceRevision) this.replaySourceLoading = false;
    }
  }
  /** 加载用户在回放页选择的平台复现日志。 */
  async loadReplayLogFile(file) {
    const sourceRevision = ++this.replaySourceRevision;
    this.analysisRequestVersion += 1;
    this.replaySourceLoading = true;
    this.setLoading(true, "\u6B63\u5728\u89E3\u6790\u590D\u73B0\u65E5\u5FD7\u2026");
    try {
      const source = await file.text();
      if (sourceRevision !== this.replaySourceRevision) return;
      const payload = JSON.parse(source);
      const replayLog = normalizeReplayLogPayload(payload);
      if (replayLog.device) this.device = replayLog.device;
      this.setReplayPlan(replayLog.plan);
      this.replayUpdates = replayLog.updates;
      this.replayGenerations = replayLog.generations;
      this.analysisRoutes = [];
      this.analysisRounds = [];
      await this.loadMoves(
        replayLog.moves,
        [],
        replayLog.loadPortReplenishments,
        file.name,
        "",
        null,
        0
      );
    } catch (error) {
      if (sourceRevision === this.replaySourceRevision) throw error;
    } finally {
      if (sourceRevision === this.replaySourceRevision) this.replaySourceLoading = false;
    }
  }
  /** 从后端保存的运行结果加载 MoveList。 */
  async loadResult(resultIdOrUrl, sourceName = "\u5F53\u524D\u8FD0\u884C\u7ED3\u679C", logUrl = "") {
    const sourceRevision = ++this.replaySourceRevision;
    const signal = this.replayRequests.signal;
    this.analysisRequestVersion += 1;
    this.replaySourceLoading = true;
    const resultUrl = resultIdOrUrl.startsWith("/") ? resultIdOrUrl : `/api/results/${encodeURIComponent(resultIdOrUrl)}`;
    this.setLoading(true, "\u6B63\u5728\u52A0\u8F7D\u8FD0\u884C\u7ED3\u679C\u2026");
    try {
      const response = await fetch(resultUrl, { cache: "no-store", signal });
      const payload = await response.json();
      if (sourceRevision !== this.replaySourceRevision) return;
      if (!response.ok) {
        const message = payload && typeof payload === "object" ? String(payload.error ?? "") : "";
        throw new Error(message || `\u670D\u52A1\u8FD4\u56DE ${response.status}`);
      }
      const resultId = resultUrl.startsWith("/api/results/") ? decodeURIComponent(resultUrl.slice("/api/results/".length)) : "";
      let hasEmbeddedPlan = false;
      if (payload && typeof payload === "object" && !Array.isArray(payload)) {
        const replayContext = payload.ReplayContext;
        if (replayContext && typeof replayContext === "object" && !Array.isArray(replayContext)) {
          const embeddedPlan = replayContext.plan;
          if (embeddedPlan && typeof embeddedPlan === "object" && !Array.isArray(embeddedPlan)) {
            const plan = embeddedPlan;
            this.device = plan.device || this.device;
            this.analysisRoutes = structuredClone(plan.routes || []);
            this.analysisRounds = structuredClone(plan.rounds || []);
            this.setReplayPlan(plan);
            hasEmbeddedPlan = true;
            this.replayUpdates = structuredClone(replayContext.updates ?? []);
            this.replayGenerations = replayCommittedGenerations(this.replayUpdates, normalizeMovePayload(payload));
          }
        }
      }
      if (!hasEmbeddedPlan) this.setReplayPlan(null);
      if (logUrl) {
        try {
          const logResponse = await fetch(logUrl, { cache: "no-store", signal });
          if (logResponse.ok) {
            const logPayload = await logResponse.json();
            if (sourceRevision !== this.replaySourceRevision) return;
            const entries = Array.isArray(logPayload) ? logPayload : logPayload?.input_data;
            const exactGenerations = Array.isArray(entries) ? replayLogContext(entries, void 0).generations : [];
            if (exactGenerations.length) this.replayGenerations = exactGenerations;
          }
        } catch {
        }
      }
      if (sourceRevision !== this.replaySourceRevision) return;
      await this.loadMoves(
        normalizeMovePayload(payload),
        normalizeDecisionTrace(payload),
        normalizeLoadPortReplenishments(payload),
        sourceName,
        resultId,
        null,
        0
      );
    } catch (error) {
      if (sourceRevision !== this.replaySourceRevision) return;
      this.showError(error instanceof Error ? error.message : String(error));
      throw error;
    } finally {
      if (sourceRevision === this.replaySourceRevision) this.replaySourceLoading = false;
    }
  }
  /** 已载入或正在载入的结果拥有独立上下文，编辑下一次测试不能覆盖其设备与代历史。 */
  get hasReplaySource() {
    return this.replaySourceLoading || this.liveSolving || this.moves.length > 0;
  }
  /** 提供后端构建工序容量上下文所需的原始 Route 和轮次配置。 */
  setAnalysisConfiguration(routes, rounds) {
    this.analysisRoutes = structuredClone(routes ?? []);
    this.analysisRounds = structuredClone(rounds ?? []);
    if (this.moves.length) void this.renderPerformance();
  }
  /** 保存当前结果的计划；替换时重置动作查询与代历史。 */
  setReplayPlan(plan) {
    this.replayPlan = plan ? structuredClone(plan) : null;
    this.replayUpdates = [];
    this.replayGenerations = [];
    this.replayDecisionCache.clear();
    this.pendingReplayDecisionKeys.clear();
    this.replayDecisionErrorKey = "";
    this.replayDecisionErrorMessage = "";
    this.liveDecision = null;
    this.liveDecisionKey = "";
    this.primitiveDecisionBoundaries = primitiveDecisionBoundaryTimes(this.moves);
    this.replayDecisionRequestVersion += 1;
    if (this.elements.exportDiagnosticButton) {
      this.elements.exportDiagnosticButton.disabled = !this.replayPlan || !this.moves.length;
    }
    if (this.moves.length) this.render();
  }
  /** 在完整 MoveList 返回前显示初始拓扑，并进入增量求解状态。 */
  beginLiveSolve(plan, sourceName = "Search Tree \u5B9E\u65F6\u6C42\u89E3") {
    this.replaySourceRevision += 1;
    this.analysisRequestVersion += 1;
    this.replaySourceLoading = false;
    this.pause();
    this.photography.cancel();
    this.photography.setAvailable(false);
    this.liveSolving = true;
    this.objectInspector.clear();
    this.moves = [];
    this.loadPortReplenishments = [];
    this.sourceName = sourceName;
    this.analysisResultId = "";
    this.analysis = null;
    this.cpuTimeMs = null;
    this.recomputeCount = 0;
    this.bottleneckSummary = null;
    this.time = 0;
    this.setReplayPlan(plan);
    this.elements.range.min = "0";
    this.elements.range.max = "0";
    this.elements.range.value = "0";
    this.elements.range.disabled = true;
    this.elements.playButton.disabled = true;
    if (this.elements.exportDiagnosticButton) this.elements.exportDiagnosticButton.disabled = true;
    this.showSingleResult();
    this.setTopologyVisible(true);
    this.render(buildWorkspaceSnapshot([], this.device, 0));
  }
  /** 用已提交根动作产生的累计 MoveList 推进实时拓扑。 */
  updateLiveMoves(rawMoves, followLatest = true, animateToLatest = false) {
    if (!this.liveSolving || !rawMoves.length) return;
    const previousTime = this.time;
    this.pause();
    this.moves = normalizeMovePayload({ MoveList: rawMoves });
    if (this.elements.exportDiagnosticButton) {
      this.elements.exportDiagnosticButton.disabled = !this.replayPlan;
    }
    this.primitiveDecisionBoundaries = primitiveDecisionBoundaryTimes(this.moves);
    const latestSnapshot = buildWorkspaceSnapshot(
      this.moves,
      this.device,
      Number.POSITIVE_INFINITY
    );
    this.elements.range.max = String(latestSnapshot.endTime);
    this.elements.range.step = latestSnapshot.endTime > 1e4 ? "1" : "0.1";
    if (animateToLatest && followLatest && latestSnapshot.endTime > previousTime + PERFORMANCE_DISPLAY_TOLERANCE) {
      this.time = Math.max(0, Math.min(previousTime, latestSnapshot.endTime));
      this.elements.range.value = String(this.time);
      this.render(buildWorkspaceSnapshot(this.moves, this.device, this.time));
      this.play();
      return;
    }
    this.time = followLatest ? latestSnapshot.endTime : Math.min(this.time, latestSnapshot.endTime);
    this.render(buildWorkspaceSnapshot(this.moves, this.device, this.time));
  }
  /** 把拓扑回放定位到某个根决策已经提交后的时刻。 */
  seekTo(time) {
    if (!this.moves.length) return;
    const bounded = Math.max(
      0,
      Math.min(finiteNumber3(time), finiteNumber3(this.elements.range.max))
    );
    this.time = bounded;
    this.elements.range.value = String(bounded);
    this.render();
  }
  /** 返回与诊断面板一致的稳态瓶颈候选利用率，供运行结果摘要复用。 */
  getBottleneckUtilization() {
    return this.bottleneckSummary ? structuredClone(this.bottleneckSummary) : null;
  }
  /** 返回当前 MoveList 在前端回放终点识别出的持片满腔死锁。 */
  getTerminalDeadlock() {
    return detectTerminalPlaybackDeadlock(this.moves, this.device, this.replayPlan);
  }
  /** 显示测试组统计，并隐藏当前单例诊断；独立回放页保留已加载的数据。 */
  showGroupAnalysis(markup) {
    this.pause();
    this.elements.empty.hidden = true;
    this.elements.content.hidden = true;
    this.elements.groupAnalysis.innerHTML = markup;
    this.elements.groupAnalysis.hidden = false;
  }
  /** 终止工作台回放及摄影，释放待处理请求。 */
  destroy() {
    this.clearReplay();
    this.photography.destroy();
  }
  /** 停止回放、撤销待处理请求并释放诊断内容，保留测试组分析报告。 */
  clearReplay() {
    this.replaySourceRevision += 1;
    this.analysisRequestVersion += 1;
    this.replayDecisionRequestVersion += 1;
    this.replayRequests.abort();
    this.replayRequests = new AbortController();
    this.replaySourceLoading = false;
    this.photography.cancel();
    this.photography.setAvailable(false);
    this.liveSolving = false;
    this.device = null;
    this.analysisRoutes = [];
    this.analysisRounds = [];
    this.moves = [];
    this.loadPortReplenishments = [];
    this.objectInspector.reset();
    this.relatedObjectFilter = null;
    this.replayPlan = null;
    this.replayUpdates = [];
    this.replayGenerations = [];
    this.liveDecision = null;
    this.liveDecisionKey = "";
    this.primitiveDecisionBoundaries = [];
    this.replayDecisionCache.clear();
    this.pendingReplayDecisionKeys.clear();
    this.replayDecisionErrorKey = "";
    this.replayDecisionErrorMessage = "";
    this.sourceName = "";
    this.analysisResultId = "";
    this.analysis = null;
    this.cpuTimeMs = null;
    this.recomputeCount = 0;
    this.bottleneckSummary = null;
    this.pendingAnalysisVersion = null;
    this.time = 0;
    this.elements.range.value = this.elements.range.max = "0";
    this.elements.range.disabled = false;
    this.elements.playButton.disabled = false;
    if (this.elements.exportDiagnosticButton) this.elements.exportDiagnosticButton.disabled = true;
    closeAnalysisWorkspace(this.elements.performance);
    for (const element of [this.elements.stage, this.elements.frontSlotOverview, this.elements.activeMoves, this.elements.decisionLens, this.elements.performance]) {
      element.innerHTML = "";
    }
    const kpis = this.root.getElementById("visualReplayKpis");
    if (kpis) kpis.textContent = "";
    this.elements.toolbar.hidden = false;
    this.elements.content.hidden = true;
    this.setTopologyVisible(false);
    this.elements.playbackEmpty.classList.remove("is-loading", "is-error");
    this.elements.playbackEmpty.innerHTML = `
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3"/><circle cx="5" cy="6" r="2"/><circle cx="19" cy="6" r="2"/><circle cx="5" cy="18" r="2"/><circle cx="19" cy="18" r="2"/><path d="m7 7.3 2.8 2.8M17 7.3l-2.8 2.8M7 16.7l2.8-2.8M17 16.7l-2.8-2.8"/></svg>
      <strong>\u7B49\u5F85\u56DE\u653E\u6570\u636E</strong>
      <span>\u6B63\u5728\u51C6\u5907\u9996\u9875\u9009\u4E2D\u7684\u6D4B\u8BD5\u7ED3\u679C\u3002</span>`;
  }
  /** 切换测试时同时清除旧回放和测试组报告，并恢复报告的生成入口。 */
  clear() {
    this.clearReplay();
    this.elements.groupAnalysis.hidden = true;
    this.elements.groupAnalysis.innerHTML = "";
    this.elements.empty.hidden = false;
    this.elements.empty.classList.remove("is-loading", "is-error");
  }
  /** 接收规范化后的 MoveList 并重置时间轴；分析保持折叠，首次展开后才请求指标。 */
  async loadMoves(moves, _decisionTrace, loadPortReplenishments, sourceName, analysisResultId, cpuTimeMs = null, recomputeCount = 0) {
    if (!moves.length) throw new Error("MoveList \u4E3A\u7A7A\uFF0C\u65E0\u6CD5\u5EFA\u7ACB\u53EF\u89C6\u5316\u56DE\u653E");
    this.pause();
    this.photography.cancel();
    this.liveSolving = false;
    this.moves = moves;
    this.loadPortReplenishments = loadPortReplenishments;
    this.primitiveDecisionBoundaries = primitiveDecisionBoundaryTimes(moves);
    this.liveDecision = null;
    this.liveDecisionKey = "";
    this.replayDecisionCache.clear();
    this.pendingReplayDecisionKeys.clear();
    this.replayDecisionErrorKey = "";
    this.replayDecisionErrorMessage = "";
    this.replayDecisionRequestVersion += 1;
    this.sourceName = sourceName;
    this.analysisResultId = analysisResultId;
    this.objectInspector.clear();
    this.analysis = null;
    this.cpuTimeMs = cpuTimeMs;
    this.recomputeCount = recomputeCount;
    this.bottleneckSummary = null;
    const snapshot = buildWorkspaceSnapshot(this.moves, this.device, 0, this.loadPortReplenishments);
    this.time = 0;
    this.elements.range.min = "0";
    this.elements.range.max = String(snapshot.endTime);
    this.elements.range.step = snapshot.endTime > 1e4 ? "1" : "0.1";
    this.elements.range.value = "0";
    this.elements.range.disabled = false;
    this.elements.playButton.disabled = false;
    if (this.elements.exportDiagnosticButton) {
      this.elements.exportDiagnosticButton.disabled = !this.replayPlan;
    }
    this.showSingleResult();
    this.setTopologyVisible(true);
    this.render(snapshot);
    this.renderPerformance(true);
  }
  /** 冻结回放输入供离屏摄影；startTime 缺省时拍当前帧，指定时独立生成该时刻画面，不推进页面时间轴。 */
  createPhotographySession(startTime) {
    if (!this.moves.length || this.liveSolving) return null;
    const moves = structuredClone(this.moves);
    const device = structuredClone(this.device);
    const replenishments = structuredClone(this.loadPortReplenishments);
    const plan = structuredClone(this.replayPlan);
    const generations = structuredClone(this.replayGenerations);
    const current = buildWorkspaceSnapshot(moves, device, startTime ?? this.time, replenishments);
    if (startTime === void 0) this.render(current);
    const renderSnapshot = (snapshot) => {
      const topologySnapshot = snapshotWithFullDeviceModules(snapshot, device);
      const stage = this.elements.stage.ownerDocument.createElement("div");
      stage.innerHTML = renderEquipmentTopology(topologySnapshot, null, void 0, device);
      const replayInput = {
        snapshot: topologySnapshot,
        moves,
        device,
        plan,
        generations,
        resolveRoute: (job) => routeByPJobName(plan, job)
      };
      annotateReplayTopology(stage, topologySnapshot, projectReplayWaferDestinations(replayInput), replayInput);
      return stage.innerHTML;
    };
    return {
      sourceName: this.sourceName,
      times: photographyCandidateTimes(moves, replenishments.map((item) => item.time), current.time, current.endTime, device),
      currentMarkup: startTime === void 0 ? this.elements.stage.innerHTML : renderSnapshot(current),
      snapshotAt: (time) => buildWorkspaceSnapshot(moves, device, time, replenishments),
      renderSnapshot
    };
  }
  /** 绑定文件、时间轴、播放和快捷控制事件。 */
  bindEvents() {
    this.elements.performance.addEventListener("change", () => {
      updateReplayThroughput(this.root, this.time, updateThroughputChartRange);
    });
    this.root.getElementById("visualWaferProgressEnabled")?.addEventListener("change", (event) => {
      this.waferProgressEnabled = event.target.checked;
      this.render();
    });
    this.root.getElementById("visualActionsEnabled")?.addEventListener("change", (event) => {
      this.actionsEnabled = event.target.checked;
      this.replayDecisionRequestVersion += 1;
      this.pendingReplayDecisionKeys.clear();
      this.render();
    });
    this.elements.importButton?.addEventListener("click", () => this.elements.fileInput.click());
    this.elements.exportDiagnosticButton?.addEventListener("click", () => {
      void this.exportDeadlockDiagnostic();
    });
    this.elements.fileInput.addEventListener("change", () => {
      const file = this.elements.fileInput.files?.item(0);
      if (!file) return;
      this.elements.fileInput.value = "";
      this.loadReplayLogFile(file).catch((error) => this.showError(error instanceof Error ? error.message : String(error)));
    });
    this.elements.range.addEventListener("input", () => {
      this.time = finiteNumber3(this.elements.range.value);
      this.render();
    });
    this.elements.playButton.addEventListener("click", () => {
      if (this.playing) this.pause();
      else this.play();
    });
    this.elements.actionStatusFilters.forEach((filter) => filter.addEventListener("change", () => {
      this.actionStatusFilters = this.elements.actionStatusFilters.filter((item) => item.checked).map((item) => item.value);
      this.render();
    }));
    this.elements.speed.addEventListener("click", (event) => {
      const button = event.target.closest("button[data-speed]");
      if (!button || !this.elements.speed.contains(button)) return;
      this.playbackSpeed = finiteNumber3(button.dataset.speed, DEFAULT_PLAYBACK_SPEED);
      this.elements.speed.querySelectorAll("button[data-speed]").forEach((item) => {
        item.setAttribute("aria-pressed", String(item === button));
      });
    });
    const skipSeconds = 15;
    this.root.getElementById("visualSkipBack")?.addEventListener("click", () => this.seekTo(this.time - skipSeconds));
    this.root.getElementById("visualSkipForward")?.addEventListener("click", () => this.seekTo(this.time + skipSeconds));
    this.elements.performanceWindow.addEventListener("change", () => {
      this.performanceWindowMode = this.elements.performanceWindow.value === "full" ? "full" : "steady";
      void this.renderPerformance();
    });
  }
  /** 导出当前回放帧及算法候选动作，供离线复现死锁。 */
  async exportDeadlockDiagnostic() {
    if (!this.moves.length || !this.replayPlan) {
      this.showError("\u5F53\u524D MoveList \u7F3A\u5C11\u5B8C\u6574\u8BA1\u5212\uFF0C\u65E0\u6CD5\u91CD\u5EFA Machine \u8BCA\u65AD\u4E0A\u4E0B\u6587");
      return;
    }
    const button = this.elements.exportDiagnosticButton;
    const signal = this.replayRequests.signal;
    if (button) button.disabled = true;
    try {
      const snapshot = buildWorkspaceSnapshot(
        this.moves,
        this.device,
        this.time,
        this.loadPortReplenishments
      );
      const result = await requestDeadlockDiagnostic({
        resultId: this.analysisResultId || void 0,
        moves: this.analysisResultId ? void 0 : this.moves,
        plan: this.analysisResultId ? void 0 : this.replayPlan,
        updates: this.analysisResultId ? void 0 : this.replayUpdates,
        time: this.time,
        includeActions: this.actionsEnabled,
        snapshot
      }, signal);
      if (signal.aborted) return;
      const downloadUrl = URL.createObjectURL(result.blob);
      const link = this.root.createElement("a");
      link.href = downloadUrl;
      link.download = result.fileName;
      link.click();
      URL.revokeObjectURL(downloadUrl);
    } catch (error) {
      if (!signal.aborted) this.showError(error instanceof Error ? error.message : String(error));
    } finally {
      if (button && !signal.aborted) button.disabled = false;
    }
  }
  /** 从当前时间开始播放；到达末尾时自动回到起点。 */
  play() {
    if (!this.moves.length || this.playing) return;
    const endTime = finiteNumber3(this.elements.range.max);
    if (this.time >= endTime) {
      this.time = 0;
      this.elements.range.value = "0";
    }
    this.playing = true;
    this.previousFrameTime = performance.now();
    this.previousRenderTime = 0;
    this.updatePlayButton();
    this.animationFrame = requestAnimationFrame((timestamp) => this.tick(timestamp));
  }
  /** 暂停回放并保留当前时间。 */
  pause() {
    this.playing = false;
    if (this.animationFrame) cancelAnimationFrame(this.animationFrame);
    this.animationFrame = 0;
    this.updatePlayButton();
  }
  /** 推进播放时钟，并按固定上限刷新 DOM。 */
  tick(timestamp) {
    if (!this.playing) return;
    const elapsedSeconds = Math.max(0, timestamp - this.previousFrameTime) / 1e3;
    this.previousFrameTime = timestamp;
    const endTime = finiteNumber3(this.elements.range.max);
    const advancedTime = Math.min(endTime, this.time + elapsedSeconds * this.playbackSpeed);
    this.time = advancedTime;
    this.elements.range.value = String(this.time);
    if (timestamp - this.previousRenderTime >= PLAYBACK_FRAME_INTERVAL_MS || this.time >= endTime) {
      this.previousRenderTime = timestamp;
      this.render();
    }
    if (!this.playing) return;
    if (this.time >= endTime) {
      this.pause();
      return;
    }
    this.animationFrame = requestAnimationFrame((nextTimestamp) => this.tick(nextTimestamp));
  }
  /** 同步播放按钮的图标和无障碍文本。 */
  updatePlayButton() {
    this.elements.playButton.innerHTML = this.playing ? `${icon("pause")}<span>\u6682\u505C</span>` : `${icon("play")}<span>\u64AD\u653E</span>`;
    this.elements.playButton.setAttribute("aria-label", this.playing ? "\u6682\u505C\u56DE\u653E" : "\u64AD\u653E\u56DE\u653E");
    this.elements.playButton.classList.toggle("is-playing", this.playing);
  }
  /** 单次结果只更新回放，不改变首页已经生成的批量报告。 */
  showSingleResult() {
    this.elements.toolbar.hidden = false;
    this.elements.content.hidden = true;
    this.elements.playbackEmpty.hidden = true;
  }
  /** 统一切换独立回放页中的概要、时间轴、拓扑与当前动作。 */
  setTopologyVisible(visible) {
    if (!visible) this.pause();
    this.elements.topologyPlayback.hidden = !visible;
    this.elements.playbackEmpty.hidden = visible;
  }
  /** 绘制当前时间对应的设备快照。 */
  render(prebuiltSnapshot) {
    if (!this.moves.length && !this.liveSolving) return;
    this.photography.setAvailable(!this.liveSolving && Boolean(this.moves.length));
    const snapshot = prebuiltSnapshot ?? buildWorkspaceSnapshot(
      this.moves,
      this.device,
      this.time,
      this.loadPortReplenishments
    );
    this.time = snapshot.time;
    this.elements.source.textContent = this.sourceName;
    this.elements.source.title = this.sourceName;
    this.elements.currentTime.textContent = formatSeconds(snapshot.time);
    this.elements.totalTime.textContent = formatSeconds(snapshot.endTime);
    this.elements.progressText.textContent = snapshot.endTime > 0 ? `${Math.round(snapshot.time / snapshot.endTime * 100)}%` : "0%";
    this.elements.moveText.textContent = `${snapshot.completedMoves} / ${snapshot.totalMoves}`;
    this.elements.waferText.textContent = String(snapshot.waferCount);
    this.elements.range.value = String(snapshot.time);
    const replayTime = this.replayDecisionTime(snapshot.time);
    const replayKey = this.replayStateKey(replayTime);
    const cachedDecision = this.replayDecisionCache.get(replayKey) ?? null;
    if (cachedDecision) {
      this.liveDecision = cachedDecision;
      this.liveDecisionKey = replayKey;
    }
    const currentDecision = this.actionsEnabled ? cachedDecision ?? (this.liveDecisionKey === replayKey ? this.liveDecision : null) : null;
    if (this.actionsEnabled && this.replayPlan && !this.liveSolving && !cachedDecision && this.liveDecisionKey !== replayKey && !this.pendingReplayDecisionKeys.has(replayKey) && this.replayDecisionErrorKey !== replayKey) {
      void this.refreshReplayDecision(replayKey, replayTime);
    }
    const topologySnapshot = snapshotWithFullDeviceModules(
      snapshotWithCandidateModules(snapshot, currentDecision, this.device),
      this.device
    );
    this.elements.stage.innerHTML = renderEquipmentTopology(
      topologySnapshot,
      currentDecision,
      void 0,
      this.device
    );
    const topologyCanvas = this.elements.stage.querySelector(".reference-grid-canvas");
    const canvasHeight = topologyCanvas?.style.getPropertyValue("--topology-canvas-height") ?? "";
    this.elements.frontSlotOverview.style.setProperty("--topology-canvas-height", canvasHeight);
    this.elements.frontSlotOverview.innerHTML = renderFrontSlotOverview(
      topologySnapshot.modules,
      topologySnapshot.waferOrigins,
      topologySnapshot.robots,
      this.device ? detectDeviceTopologyLayout(this.device) : topologySnapshot.topologyLayout ?? detectTopologyLayout(topologySnapshot.modules, topologySnapshot.robots.length),
      this.device
    );
    this.configureTopologyCanvas();
    const replayInput = {
      snapshot: topologySnapshot,
      moves: this.moves,
      device: this.device,
      plan: this.replayPlan,
      generations: this.replayGenerations,
      resolveRoute: (job) => routeByPJobName(this.replayPlan, job)
    };
    const destinations = projectReplayWaferDestinations(replayInput);
    annotateReplayTopology(this.elements.stage, topologySnapshot, destinations, replayInput);
    this.objectInspector.update({ ...replayInput, destinations, decision: currentDecision });
    const requestState = this.pendingReplayDecisionKeys.has(replayKey) ? "loading" : this.replayDecisionErrorKey === replayKey ? "error" : "idle";
    const relatedActions = currentDecision?.actionDiagnostics.filter((action) => !this.relatedObjectFilter || replayObjectIsCurrent(replayInput, this.relatedObjectFilter) && replayActionMatchesObject(action, this.relatedObjectFilter)) ?? [];
    this.elements.decisionLens.innerHTML = !this.actionsEnabled ? "" : renderDecisionLens(
      currentDecision && this.relatedObjectFilter ? {
        ...currentDecision,
        actionDiagnostics: relatedActions,
        actionCounts: {
          enabled: relatedActions.filter((action) => action.status === "enabled").length,
          "physical-blocked": relatedActions.filter((action) => action.status === "physical-blocked").length,
          "deadlock-blocked": relatedActions.filter((action) => action.status === "deadlock-blocked").length
        }
      } : currentDecision,
      requestState,
      this.replayDecisionErrorMessage,
      this.actionStatusFilters
    );
    const progressPanel = this.root.getElementById("visualWaferProgress");
    if (progressPanel) {
      progressPanel.hidden = !this.waferProgressEnabled;
      updateWaferProgressPanel(progressPanel, this.waferProgressEnabled ? renderWaferDispatchProgress(
        this.moves,
        snapshot,
        this.device,
        (job) => routeByPJobName(this.replayPlan, job)
      ) : "");
    }
    const filters = this.root.querySelector(".action-filter-controls");
    if (filters) filters.hidden = !this.actionsEnabled;
    if (this.analysis) updateReplayThroughput(this.root, this.time, updateThroughputChartRange);
    this.elements.activeMoves.innerHTML = snapshot.activeMoves.length ? snapshot.activeMoves.map((move) => `
        <li>
          <span class="active-move-id">#${finiteNumber3(move.MoveID)}</span>
          <strong>${escapeHtml2(MOVE_NAMES2[finiteNumber3(move.MoveType, -1)] ?? `\u52A8\u4F5C ${move.MoveType}`)}</strong>
          <span>${escapeHtml2(move.ModuleName || activeTarget(move) || "\u2014")}</span>
          <time>${formatSeconds(finiteNumber3(move.StartTime))}\u2013${formatSeconds(finiteNumber3(move.EndTime))} s</time>
        </li>`).join("") : '<li class="active-move-empty">\u5F53\u524D\u65F6\u523B\u6CA1\u6709\u6267\u884C\u4E2D\u7684\u52A8\u4F5C</li>';
  }
  /** 返回不晚于当前时刻的最近原子动作边界。 */
  replayDecisionTime(time) {
    let decisionTime = 0;
    for (const boundary of this.currentDecisionBoundaries()) {
      if (boundary > time + PERFORMANCE_DISPLAY_TOLERANCE) break;
      decisionTime = boundary;
    }
    return decisionTime;
  }
  /** 动作接口在每个 Pick、Place、Swap 完成边界更新。 */
  currentDecisionBoundaries() {
    return this.primitiveDecisionBoundaries;
  }
  /** 每个原子动作边界只请求一次算法接口。 */
  replayStateKey(replayTime) {
    return `actions@${replayTime.toFixed(6)}`;
  }
  /** 异步请求当前 Machine 候选；过期响应不会覆盖用户已经拖到的新时刻。 */
  async refreshReplayDecision(replayKey, replayTime) {
    const requestVersion = ++this.replayDecisionRequestVersion;
    const signal = this.replayRequests.signal;
    this.pendingReplayDecisionKeys.add(replayKey);
    if (this.replayDecisionErrorKey === replayKey) {
      this.replayDecisionErrorKey = "";
      this.replayDecisionErrorMessage = "";
    }
    let renderFailure = false;
    try {
      const rawDecision = await requestReplayDecision({
        resultId: this.analysisResultId || void 0,
        moves: this.analysisResultId ? void 0 : this.moves,
        plan: this.replayPlan,
        updates: this.analysisResultId ? void 0 : this.replayUpdates,
        time: replayTime
      }, signal);
      const decision = normalizeDecisionTrace({ DecisionTrace: [rawDecision] })[0] ?? null;
      if (requestVersion !== this.replayDecisionRequestVersion || !decision) return;
      this.replayDecisionCache.set(replayKey, decision);
      const currentReplayTime = this.replayDecisionTime(this.time);
      if (this.replayStateKey(currentReplayTime) !== replayKey) return;
      this.liveDecision = decision;
      this.liveDecisionKey = replayKey;
      this.render();
    } catch (error) {
      if (requestVersion === this.replayDecisionRequestVersion) {
        this.replayDecisionErrorKey = replayKey;
        this.replayDecisionErrorMessage = error instanceof Error ? error.message : String(error);
        renderFailure = true;
      }
    } finally {
      if (!signal.aborted) this.pendingReplayDecisionKeys.delete(replayKey);
      if (renderFailure && this.replayStateKey(this.replayDecisionTime(this.time)) === replayKey) {
        this.render();
      }
    }
  }
  /** 使旧指标失效并挂载按需分析入口；新来源重置展开状态，不自动请求服务端。 */
  renderPerformance(resetExpanded = false) {
    this.analysisRequestVersion += 1;
    this.analysis = null;
    this.bottleneckSummary = null;
    const kpis = this.root.getElementById("visualReplayKpis");
    if (kpis) kpis.textContent = "\u5C55\u5F00\u4E0B\u65B9\u5206\u6790\u9762\u677F\u67E5\u770B\u6307\u6807";
    this.elements.performance.innerHTML = renderAnalysisPlaceholder(
      '<div class="analysis-loading-state">\u5C55\u5F00\u540E\u8BA1\u7B97\u5F53\u524D\u7ED3\u679C\u7684\u5206\u6790\u6307\u6807\u3002</div>'
    );
    mountAnalysisWorkspace(this.elements.performance, updateThroughputChartRange, {
      resetExpanded,
      onExpand: () => {
        void this.loadPerformance();
      }
    });
  }
  /** 首次展开或重试时请求指标；重复展开复用结果，过期响应不得覆盖新来源。 */
  async loadPerformance() {
    if (!this.moves.length) return;
    const requestVersion = this.analysisRequestVersion;
    if (this.analysis || this.pendingAnalysisVersion === requestVersion) return;
    this.pendingAnalysisVersion = requestVersion;
    for (const id of ["visualReplayKpis"]) {
      const container = this.root.getElementById(id);
      if (container) container.textContent = "\u6B63\u5728\u8BA1\u7B97\u6307\u6807\u2026";
    }
    this.elements.performance.innerHTML = renderAnalysisPlaceholder(`
      <div class="analysis-loading-state" role="status" aria-live="polite" aria-busy="true">
        <span class="analysis-loading-spinner" aria-hidden="true"></span>
        <strong>\u6B63\u5728\u8BA1\u7B97\u5206\u6790\u6307\u6807\u2026</strong>
        <span>\u6B63\u5728\u5206\u6790\u4EA7\u80FD\u3001\u8D44\u6E90\u5229\u7528\u7387\u4E0E\u6676\u5706\u9A7B\u7559\uFF0C\u8BF7\u7A0D\u5019</span>
        <div class="analysis-loading-progress" role="progressbar" aria-label="\u5206\u6790\u6307\u6807\u8BA1\u7B97\u4E2D"><i></i></div>
      </div>`);
    mountAnalysisWorkspace(this.elements.performance, updateThroughputChartRange, {
      onExpand: () => {
        void this.loadPerformance();
      }
    });
    try {
      const result = await requestScheduleAnalysis({
        ...this.analysisResultId ? { resultId: this.analysisResultId } : { moves: this.moves },
        device: this.device,
        windowMode: this.performanceWindowMode,
        routes: this.analysisRoutes,
        rounds: this.analysisRounds,
        cpuTimeMs: this.analysisResultId ? void 0 : this.cpuTimeMs,
        recomputeCount: this.analysisResultId ? void 0 : this.recomputeCount,
        replayContext: this.analysisResultId ? void 0 : { plan: this.replayPlan, updates: this.replayUpdates }
      }, this.replayRequests.signal);
      if (requestVersion !== this.analysisRequestVersion) return;
      const analysis = result.analysis;
      this.analysis = analysis;
      this.bottleneckSummary = result.bottleneck;
      this.elements.performance.innerHTML = renderSchedulePerformance(analysis);
      const overview = this.elements.performance.querySelector(".overview-card");
      const kpis = this.root.getElementById("visualReplayKpis");
      if (overview) {
        if (kpis) {
          kpis.innerHTML = overview.outerHTML;
          const labels = kpis.querySelectorAll(".performance-kpi-label > span:first-child");
          ["\u4EA7\u80FD \xB7 \u622A\u81F3\u5F53\u524D", "\u5E73\u5747\u91CD\u7B97 \xB7 \u6574\u6B21", "\u74F6\u9888\u5229\u7528\u7387 \xB7 \u7EDF\u8BA1\u7A97", "LoadLock \u6548\u7387 \xB7 \u6574\u6B21", "\u8D44\u6E90\u8FBE\u6210\u7387 \xB7 \u5C45\u4E2D\u6837\u672C"].forEach((label, index) => {
            if (labels[index]) labels[index].textContent = label;
          });
          const help = kpis.querySelector(".is-primary .performance-kpi-help");
          if (help) {
            help.setAttribute("aria-label", "\u622A\u81F3\u56DE\u653E\u65F6\u523B\u7684\u4EA7\u80FD\uFF0C\u4E0E\u4E0B\u65B9\u8D8B\u52BF\u56FE\u6240\u9009\u53E3\u5F84\u4E00\u81F4\uFF1B\u6837\u672C\u4E0D\u8DB3\u65F6\u4E0D\u663E\u793A\u6570\u503C");
            const tooltip = help.querySelector(".performance-kpi-tooltip");
            if (tooltip) tooltip.textContent = help.getAttribute("aria-label");
          }
        }
        overview.remove();
      }
      mountAnalysisWorkspace(this.elements.performance, updateThroughputChartRange, {
        onExpand: () => {
          void this.loadPerformance();
        }
      });
      updateReplayThroughput(this.root, this.time, updateThroughputChartRange);
      const windowSlot = this.elements.performance.querySelector(".bottleneck-window-slot");
      if (windowSlot) {
        this.elements.performanceWindow.tabIndex = 0;
        windowSlot.append(this.elements.performanceWindow);
      }
      this.elements.performance.querySelectorAll(".residence-metric-scroll").forEach((scroller) => {
        scroller.scrollLeft = scroller.scrollWidth;
      });
    } catch (error) {
      if (requestVersion !== this.analysisRequestVersion) return;
      this.analysis = null;
      this.bottleneckSummary = null;
      for (const id of ["visualReplayKpis"]) {
        const container = this.root.getElementById(id);
        if (container) container.textContent = "\u6307\u6807\u8BA1\u7B97\u5931\u8D25\uFF0C\u8BF7\u5728\u4E0B\u65B9\u5206\u6790\u533A\u91CD\u65B0\u52A0\u8F7D";
      }
      this.elements.performance.innerHTML = renderAnalysisPlaceholder(`
        <div class="analysis-error-state" role="alert">
          <strong>\u6570\u636E\u83B7\u53D6\u5931\u8D25</strong>
          <span>${escapeHtml2(error instanceof Error ? error.message : String(error))}</span>
          <button class="analysis-secondary-button" type="button" data-performance-retry>\u91CD\u65B0\u52A0\u8F7D</button>
        </div>`);
      mountAnalysisWorkspace(this.elements.performance, updateThroughputChartRange);
      this.elements.performance.querySelectorAll("[data-performance-retry]").forEach((button) => {
        button.addEventListener("click", () => {
          void this.loadPerformance();
        });
      });
    } finally {
      if (this.pendingAnalysisVersion === requestVersion) this.pendingAnalysisVersion = null;
    }
  }
  /** 显示加载状态并保留明确的系统反馈。 */
  setLoading(loading, message) {
    this.pause();
    this.photography.cancel();
    this.photography.setAvailable(false);
    this.setTopologyVisible(false);
    this.elements.toolbar.hidden = false;
    this.elements.content.hidden = true;
    this.elements.playbackEmpty.hidden = false;
    this.elements.playbackEmpty.classList.toggle("is-loading", loading);
    this.elements.playbackEmpty.classList.remove("is-error");
    const loadingMarkup = loading ? `<span class="visual-loader" aria-hidden="true"></span><strong>${escapeHtml2(message)}</strong>` : `<strong>${escapeHtml2(message)}</strong>`;
    this.elements.playbackEmpty.innerHTML = loadingMarkup;
  }
  /** 在工作台空状态中显示可恢复的错误。 */
  showError(message) {
    this.pause();
    this.photography.cancel();
    this.photography.setAvailable(false);
    this.setTopologyVisible(false);
    this.elements.toolbar.hidden = false;
    this.elements.content.hidden = true;
    this.elements.playbackEmpty.hidden = false;
    this.elements.playbackEmpty.classList.remove("is-loading");
    this.elements.playbackEmpty.classList.add("is-error");
    const errorMarkup = `
      <strong>\u65E0\u6CD5\u663E\u793A\u56DE\u653E</strong>
      <span>${escapeHtml2(message)}</span>
      <span>\u53EF\u8FD4\u56DE\u9996\u9875\u91CD\u65B0\u6253\u5F00\uFF0C\u6216\u4F7F\u7528\u201C\u5BFC\u5165\u65E5\u5FD7\u201D\u9009\u62E9\u590D\u73B0\u6587\u4EF6\u3002</span>`;
    this.elements.playbackEmpty.innerHTML = errorMarkup;
  }
};
function createVisualizationWorkspace(root = document) {
  return new VisualizationWorkspace(root);
}

// src/result_artifact_urls.ts
function movelistResultSourceUrl(source, pageUrl) {
  const page = new URL(pageUrl);
  const result = new URL(source, page);
  if (result.origin !== page.origin || !/^\/api\/results\/[^/]+$/.test(result.pathname)) {
    return source;
  }
  result.searchParams.set("view", "movelist");
  return source.startsWith("/") && !source.startsWith("//") ? `${result.pathname}${result.search}${result.hash}` : result.href;
}
// Annotate the CommonJS export names for ESM import in node:
0 && (module.exports = {
  ReplayObjectInspectorController,
  annotateReplayTopology,
  applyReplayObjectSelection,
  atmosphereRailMotion,
  buildWorkspaceSnapshot,
  completedThroughputCount,
  configuredRobotArms,
  createVisualizationWorkspace,
  decisionAtTime,
  decisionBoundaryTimes,
  decisionSpaceSignature,
  detectDeviceTopologyLayout,
  detectTerminalPlaybackDeadlock,
  detectTopologyLayout,
  groupedBottleneckResources,
  isAnalysisViewVisible,
  mountAnalysisWorkspace,
  mountReplayInspectorDock,
  movelistResultSourceUrl,
  normalizeDecisionTrace,
  normalizeLoadPortReplenishments,
  normalizeMovePayload,
  normalizeReplayLogPayload,
  primitiveDecisionBoundaryTimes,
  projectReplayObjectDetails,
  projectReplayWaferDestinations,
  projectTopologyTransfers,
  renderDecisionLens,
  renderEquipmentTopology,
  renderFrontSlotOverview,
  renderParallelRobotArms,
  renderReplayObjectDetails,
  renderSchedulePerformance,
  renderTestGroupAnalysis,
  renderThroughputChart,
  renderWaferDispatchProgress,
  renderWaferResidenceChart,
  replayActionMatchesObject,
  replayCommittedGenerations,
  replayLogContext,
  replayMaterialInstanceKey,
  replayMoveMatchesObject,
  replayMoveMaterials,
  replayObjectEvents,
  replayObjectIsCurrent,
  replayObjectKey,
  replayWaferWaitingSeconds,
  robotArmAnimation,
  robotArmGeometry,
  robotSlotWafers,
  robotTransferReach,
  setReplayDockExpanded,
  setReplayInspectorExpanded,
  simplifyThroughputPoints,
  snapshotWithFullDeviceModules,
  testGroupSummaryCsv,
  updateReplayThroughput,
  updateWaferProgressPanel,
  waferDispatchProgress
});
