/**
 * 测试组分析报告视图：负责逐测试指标表、报告操作区和 CSV 导出内容。
 * 本模块只生成展示标记，不持有结果页与分析页之间的导航状态。
 * CSV 只导出本次勾选并计算的指标列。表头带单位，数值单元格不含单位；页面表格仍附加单位以便阅读。
 */
import type { TestGroupPerformanceSummary } from "./analysis_contracts";

type TestGroupCasePerformance = TestGroupPerformanceSummary["cases"][number];

/** 汇总上界范围、限制资源与缺失原因，供报告、首页与回放采用同一说明。 */
export function resourceCapacityDetail(item: { resourceCapacity?: import("./analysis_contracts").ResourceCapacityMetric | null }): string {
  const metric = item.resourceCapacity;
  if (!metric) return "尚未计算资源上界";
  return [metric.detail, metric.upperBoundWph != null ? `资源上界 ${metric.upperBoundWph.toFixed(1)} 片/h` : "",
    metric.limitingResources?.length ? `限制资源：${metric.limitingResources.join("、")}` : "",
    metric.relaxations?.length ? `放松条件：${metric.relaxations.join("；")}` : ""].filter(Boolean).join("；");
}

function escapeHtml(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function finiteText(
  value: number | null,
  digits: number,
  suffix = "",
): string {
  return value === null || !Number.isFinite(value)
    ? "—"
    : `${value.toFixed(digits)}${suffix}`;
}

function percentText(value: number | null, fromRatio = false): string {
  const normalized = value === null ? null : value * (fromRatio ? 100 : 1);
  return finiteText(normalized, 2, "%");
}

function durationText(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "—";
  return value >= 1000
    ? `${(value / 1000).toFixed(2)} s`
    : `${value.toFixed(1)} ms`;
}

/** 将有限数值格式化为不含单位的 CSV 单元格，供电子表格按数字处理。 */
function csvNumber(value: number | null, digits: number): string {
  return value === null || !Number.isFinite(value) ? "—" : value.toFixed(digits);
}

/** 将比率或百分比格式化为不含百分号的数值单元格。 */
function csvPercent(value: number | null, fromRatio = false): string {
  const normalized = value === null ? null : value * (fromRatio ? 100 : 1);
  return csvNumber(normalized, 2);
}

function caseLabel(item: TestGroupCasePerformance, index: number): string {
  return item.name || `t${index + 1}`;
}

function csvEscape(value: string): string {
  return /[",\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}

const DEFAULT_SELECTED_METRIC_IDS = [
  "throughput", "average_recompute_time", "company_capacity_baseline",
  "company_capacity_ratio", "bottleneck_candidates", "makespan", "validation",
  "cpu_time", "departure_interval_cv", "process_chamber_dwell",
  "robot_wafer_dwell", "system_residence", "system_residence_cv",
];

/** 解析本次分析实际勾选并计算的指标，缺省时与报告表默认列一致。 */
function selectedMetricIds(summary: TestGroupPerformanceSummary): Set<string> {
  return new Set(summary.selectedMetricIds ?? DEFAULT_SELECTED_METRIC_IDS);
}

function validationText(item: TestGroupCasePerformance): string {
  if (item.analysisStatus && item.analysisStatus !== "completed") {
    return item.error || item.analysisStatus || "—";
  }
  return item.validationPassed ? "通过" : (item.validation || item.status || "—");
}

type CsvColumn = {
  metricId: string;
  header: string;
  value: (item: TestGroupCasePerformance, summary: TestGroupPerformanceSummary) => string;
};

export const CSV_COLUMNS: CsvColumn[] = [
  { metricId: "throughput", header: "产能（片/小时）", value: (item) => csvNumber(item.throughputPerHour, 1) },
  { metricId: "average_recompute_time", header: "平均重算时间（ms）", value: (item) => csvNumber(item.averageRecomputeTimeMs ?? null, 1) },
  { metricId: "company_capacity_baseline", header: "产能基线（片/小时）", value: (item) => csvNumber(item.companyCapacityBaselineWph ?? null, 1) },
  { metricId: "company_capacity_ratio", header: "产能比", value: (item) => csvNumber(item.companyCapacityRatio ?? null, 2) },
  { metricId: "resource_capacity_upper_bound", header: "资源产能上界（片/小时）", value: (item) => csvNumber(item.resourceCapacity?.upperBoundWph ?? null, 1) },
  { metricId: "resource_capacity_attainment", header: "资源上界达成率（%）", value: (item) => csvPercent(item.resourceCapacity?.attainmentRatio ?? null, true) },
  { metricId: "bottleneck_candidates", header: "瓶颈利用率（%）", value: (item) => csvPercent(item.bottleneckUtilization, true) },
  { metricId: "makespan", header: "Makespan（s）", value: (item) => csvNumber(item.makespan, 2) },
  { metricId: "validation", header: "校验结果", value: validationText },
  { metricId: "cpu_time", header: "算法总耗时（ms）", value: (item) => csvNumber(item.cpuTimeMs, 1) },
  { metricId: "departure_interval_cv", header: "出站 CV", value: (item) => csvNumber(item.departureIntervalCv, 2) },
  { metricId: "process_chamber_dwell", header: "加工腔驻留均值（s）", value: (item) => csvNumber(item.processChamberDwellMeanSeconds, 2) },
  { metricId: "robot_wafer_dwell", header: "机器手驻留均值（s）", value: (item) => csvNumber(item.robotWaferDwellMeanSeconds, 2) },
  { metricId: "system_residence", header: "系统停留均值（s）", value: (item) => csvNumber(item.waferSystemResidenceMeanSeconds, 2) },
  { metricId: "system_residence_cv", header: "系统停留 CV", value: (item) => csvNumber(item.waferSystemResidenceCv, 2) },
  { metricId: "loadlock_wafers_per_cycle", header: "LoadLock 每周期晶圆（片）", value: (item) => csvNumber(item.loadLockWafersPerCycle, 2) },
  { metricId: "loadlock_full_cycle_ratio", header: "LoadLock 满载周期率（%）", value: (item) => csvPercent(item.loadLockFullCycleRatio, true) },
  { metricId: "loadlock_empty_cycle_ratio", header: "LoadLock 空载周期率（%）", value: (item) => csvPercent(item.loadLockEmptyCycleRatio, true) },
];

/** 将本次勾选并计算的指标序列化为 CSV 文本（含中文表头，Excel 可直接打开）。 */
export function testGroupSummaryCsv(summary: TestGroupPerformanceSummary): string {
  const selected = selectedMetricIds(summary);
  const columns = CSV_COLUMNS.filter((column) => selected.has(column.metricId));
  const headers = ["测试", ...columns.map((column) => column.header)];
  const rows = summary.cases.map((item, index) => [
    caseLabel(item, index),
    ...columns.map((column) => column.value(item, summary)),
  ].map(csvEscape));
  return [headers.map(csvEscape).join(","), ...rows.map(row => row.join(","))].join("\r\n");
}

/** 按勾选指标生成逐测试数据行；每个指标固定占一列，缺失结果保留占位。 */
function resultTable(summary: TestGroupPerformanceSummary, selected: Set<string>): string {
  return summary.cases.map((item, index) => {
    const cells = [`<th scope="row">${escapeHtml(caseLabel(item, index))}</th>`];
    if (selected.has("throughput")) cells.push(`<td>${finiteText(item.throughputPerHour, 1, " 片/h")}</td>`);
    if (selected.has("average_recompute_time")) cells.push(`<td>${durationText(item.averageRecomputeTimeMs ?? null)}</td>`);
    if (selected.has("company_capacity_baseline")) cells.push(`<td>${finiteText(item.companyCapacityBaselineWph ?? null, 1, " 片/h")}</td>`);
    if (selected.has("company_capacity_ratio")) {
      const ratio = item.companyCapacityRatio ?? null;
      cells.push(`<td class="${(ratio ?? 1) < 1 ? "loss" : "gain"}">${finiteText(ratio, 2)}</td>`);
    }
    if (selected.has("resource_capacity_upper_bound")) cells.push(`<td title="${escapeHtml(resourceCapacityDetail(item))}">${finiteText(item.resourceCapacity?.upperBoundWph ?? null, 1, " 片/h")}</td>`);
    if (selected.has("resource_capacity_attainment")) cells.push(`<td title="${escapeHtml(resourceCapacityDetail(item))}">${percentText(item.resourceCapacity?.attainmentRatio ?? null, true)}${item.resourceCapacity?.status === "window-exceeds-bound" ? " · 窗口超界" : ""}</td>`);
    if (selected.has("bottleneck_candidates")) cells.push(`<td>${percentText(item.bottleneckUtilization, true)}</td>`);
    if (selected.has("makespan")) cells.push(`<td>${finiteText(item.makespan, 2, " s")}</td>`);
    if (selected.has("validation")) cells.push(`<td>${item.analysisStatus && item.analysisStatus !== "completed"
      ? `<span class="group-fail">${escapeHtml(item.error || item.analysisStatus)}</span>`
      : item.validationPassed ? '<span class="group-pass">通过</span>' : `<span class="group-fail">${escapeHtml(item.validation || item.status)}</span>`}</td>`);
    if (selected.has("cpu_time")) cells.push(`<td>${durationText(item.cpuTimeMs)}</td>`);
    if (selected.has("departure_interval_cv")) cells.push(`<td>${finiteText(item.departureIntervalCv, 2)}</td>`);
    if (selected.has("process_chamber_dwell")) cells.push(`<td>${finiteText(item.processChamberDwellMeanSeconds, 2, " s")}</td>`);
    if (selected.has("robot_wafer_dwell")) cells.push(`<td>${finiteText(item.robotWaferDwellMeanSeconds, 2, " s")}</td>`);
    if (selected.has("system_residence")) cells.push(`<td>${finiteText(item.waferSystemResidenceMeanSeconds, 2, " s")}</td>`);
    if (selected.has("system_residence_cv")) cells.push(`<td>${finiteText(item.waferSystemResidenceCv, 2)}</td>`);
    if (selected.has("loadlock_wafers_per_cycle")) cells.push(`<td>${finiteText(item.loadLockWafersPerCycle, 2, " 片")}</td>`);
    if (selected.has("loadlock_full_cycle_ratio")) cells.push(`<td>${percentText(item.loadLockFullCycleRatio, true)}</td>`);
    if (selected.has("loadlock_empty_cycle_ratio")) cells.push(`<td>${percentText(item.loadLockEmptyCycleRatio, true)}</td>`);
    const rowClasses = [
      item.analysisStatus && item.analysisStatus !== "completed" ? "is-incomplete" : "",
    ].filter(Boolean).join(" ");
    const columns = CSV_COLUMNS.filter(column => selected.has(column.metricId));
    const sortable = cells.map((cell, i) => i ? cell.replace("<td", `<td data-sort-value="${escapeHtml(columns[i - 1].value(item, summary))}"`) : cell);
    return `<tr${rowClasses ? ` class="${rowClasses}"` : ""}>${sortable.join("")}</tr>`;
  }).join("");
}

/** 绘制测试组的多维结果分析，不生成跨量纲综合分数。 */
export function renderTestGroupAnalysis(
  summary: TestGroupPerformanceSummary,
  groupName: string,
): string {
  const selected = selectedMetricIds(summary);
  selected.add("throughput");
  selected.add("average_recompute_time");
  const tableHeaders = ["<th>测试</th>"];
  if (selected.has("throughput")) tableHeaders.push("<th>产能</th>");
  if (selected.has("average_recompute_time")) tableHeaders.push("<th>平均重算时间</th>");
  if (selected.has("company_capacity_baseline")) tableHeaders.push("<th>产能基线</th>");
  if (selected.has("company_capacity_ratio")) tableHeaders.push("<th>产能比</th>");
  if (selected.has("resource_capacity_upper_bound")) tableHeaders.push("<th>资源产能上界</th>");
  if (selected.has("resource_capacity_attainment")) tableHeaders.push("<th>资源上界达成率</th>");
  if (selected.has("bottleneck_candidates")) tableHeaders.push("<th>瓶颈利用率</th>");
  if (selected.has("makespan")) tableHeaders.push("<th>Makespan</th>");
  if (selected.has("validation")) tableHeaders.push("<th>校验结果</th>");
  if (selected.has("cpu_time")) tableHeaders.push("<th>算法总耗时</th>");
  if (selected.has("departure_interval_cv")) tableHeaders.push("<th>出站 CV</th>");
  if (selected.has("process_chamber_dwell")) tableHeaders.push("<th>加工腔驻留均值</th>");
  if (selected.has("robot_wafer_dwell")) tableHeaders.push("<th>机器手驻留均值</th>");
  if (selected.has("system_residence")) tableHeaders.push("<th>系统停留均值</th>");
  if (selected.has("system_residence_cv")) tableHeaders.push("<th>系统停留 CV</th>");
  if (selected.has("loadlock_wafers_per_cycle")) tableHeaders.push("<th>LoadLock 每周期晶圆</th>");
  if (selected.has("loadlock_full_cycle_ratio")) tableHeaders.push("<th>LoadLock 满载周期率</th>");
  if (selected.has("loadlock_empty_cycle_ratio")) tableHeaders.push("<th>LoadLock 空载周期率</th>");
  return `
    <div class="group-analysis-actions">
      <button class="btn small" type="button" data-return-run-results>← 返回运行结果</button>
      <button class="btn small" type="button" data-reconfigure-analysis>重新选择指标与测试</button>
      <button type="button" class="btn small" data-group-export-csv>导出 CSV</button>
    </div>
    ${summary.timedOut ? '<p class="group-analysis-warning">已达到时间预算，报告保留已完成的部分。</p>' : ""}
    <div class="table-responsive group-analysis-table-scroll" tabindex="0" role="region" aria-label="逐测试分析报告，可横向滚动">
        <table class="table-custom group-analysis-table">
          <caption class="sr-only">${escapeHtml(groupName || "当前测试组")}逐测试指标</caption>
          <thead><tr>${tableHeaders.map((header, index) => index === 0 ? header.replace("<th>", '<th scope="col">') : header.replace("<th>", `<th scope="col" aria-sort="none"><button type="button" data-analysis-sort="${index}">`).replace("</th>", " ↕</button></th>")).join("")}</tr></thead>
          <tbody>${resultTable(summary, selected)}</tbody>
        </table>
    </div>`;
}

/** 按指标原值排序，缺失值始终排在最后。 */
export function bindGroupAnalysisSort(panel: HTMLElement): void {
  panel.querySelectorAll<HTMLButtonElement>("[data-analysis-sort]").forEach(button => button.addEventListener("click", () => {
    const table = button.closest("table")!;
    const header = button.closest("th")!;
    const ascending = header.getAttribute("aria-sort") !== "ascending";
    table.querySelectorAll("thead th").forEach(item => item.setAttribute("aria-sort", "none"));
    header.setAttribute("aria-sort", ascending ? "ascending" : "descending");
    const body = table.tBodies[0], index = Number(button.dataset.analysisSort);
    const rows = Array.from(body.rows);
    rows.sort((left, right) => {
      const a = left.cells[index]?.dataset.sortValue || "—", b = right.cells[index]?.dataset.sortValue || "—";
      if (a === "—" || b === "—") return a === b ? 0 : a === "—" ? 1 : -1;
      const x = Number(a), y = Number(b);
      const comparison = Number.isFinite(x) && Number.isFinite(y) ? x - y : a.localeCompare(b, "zh-CN", {numeric: true});
      return ascending ? comparison : -comparison;
    });
    body.append(...rows);
  }));
}
