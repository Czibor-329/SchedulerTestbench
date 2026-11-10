/**
 * WAC 清洁研究页。渲染统一文档，按需查询固定前向循环的周期候选和资源上界。
 * 表单使用整数秒和每腔清洁阈值，浏览器只展示结果，不重算排程或修改设备数据。
 */
import {requestJson} from "./api_client";
import {renderDocumentationMarkdown} from "./documentation_view";
import {escapeHtml} from "./theory_capacity_view";

const STUDY_SLUG = "algorithm-wac-capacity";
const QUERY_HEADING = "比较周期清洁策略";
const STUDY_ENDPOINT = "/api/theory-capacity/vacuum-cleaning-study";
const PARAMETERS = [
  {name: "processing", label: "每片加工（秒）", value: 20, min: 0, max: 3600},
  {name: "cleaning", label: "一次 WAC（秒）", value: 120, min: 0, max: 3600},
  {name: "threshold", label: "每腔 WAC 阈值（片）", value: 2, min: 1, max: 25},
  {name: "handling", label: "一次取或放（秒）", value: 5, min: 1, max: 60},
  {name: "travel", label: "异站转位（秒）", value: 2, min: 0, max: 60},
] as const;
const initializedRoots = new WeakSet<HTMLElement>();
const numberFormat = new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 2});

type StudyParameters = Record<typeof PARAMETERS[number]["name"], number>;

interface WitnessSpan {start: number; end: number}

interface CleaningCycle {
  periodSeconds: number;
  wafersPerPeriod: number;
  secondsPerWafer: number;
  suppressedRefills: number;
  refillCount: number;
  waitingCleanSwaps: number;
  sources: Array<{phases: number[]; delayUnloads: number; skipMask: number}>;
  services: Array<{kind: "swap" | "unload" | "refill"; pm: number; due: boolean}>;
  serviceStartSeconds: number[];
  validation: {valid: boolean; checkedActions: number; checkedBoundaries: number[]};
  witness: {
    initial: Array<{cleanUntil: number | null; processReady: number | null}>;
    actions: Array<WitnessSpan & {kind: "pick" | "place" | "travel"; station: string; source?: string}>;
    processes: Array<WitnessSpan & {pm: number}>;
    cleans: Array<WitnessSpan & {pm: number}>;
  };
}

interface CleaningComparison {
  chambers: number;
  baselineWph: number;
  bestWph: number;
  resourceUpperWph: number;
  improvementPercent: number;
  enumeration: {attempted: number; uniqueWords: number; complete: boolean; exhaustivePhases: boolean};
  baseline: CleaningCycle;
  best: CleaningCycle;
}

interface CleaningStudy {
  parameters: StudyParameters;
  scope: string[];
  rows: CleaningComparison[];
}

/** 用周期总时长和实际交付量解释平均片间隔。 */
function cycleSummary(cycle: CleaningCycle): string {
  return `${numberFormat.format(cycle.periodSeconds)} 秒 / ${numberFormat.format(cycle.wafersPerPeriod)} 片 = ${numberFormat.format(cycle.secondsPerWafer)} 秒/片`;
}

/** 从已回放的区段绘制一个周期，跨边界加工与清洁按显示区间裁切。 */
function renderTimeline(cycle: CleaningCycle): string {
  const {periodSeconds, witness} = cycle;
  const chart = {width: 760, left: 68, right: 22, top: 12, laneHeight: 28, barHeight: 14, axisHeight: 22};
  const lanes = ["VTR", ...witness.initial.map((_, index) => `PM${index + 1}`)];
  const axis = chart.top + lanes.length * chart.laneHeight;
  const x = (seconds: number) => chart.left + seconds / periodSeconds * (chart.width - chart.left - chart.right);
  const y = (lane: number) => chart.top + lane * chart.laneHeight;

  /** 将单段活动映射到指定资源行，零秒事件用细线定位。 */
  function bar(span: WitnessSpan, lane: number, style: string, label: string): string {
    if (span.start >= periodSeconds || span.end < 0) return "";
    const start = x(Math.max(0, span.start));
    const end = x(Math.min(periodSeconds, span.end));
    const title = `${label} ${numberFormat.format(span.start)}–${numberFormat.format(span.end)} 秒`;
    return `<rect class="${style}" x="${start}" y="${y(lane)}" width="${Math.max(1, end - start)}" height="${chart.barHeight}"><title>${escapeHtml(title)}</title></rect>`;
  }
  const marks = Array.from({length: 5}, (_, index) => {
    const time = periodSeconds * index / 4;
    return `<path class="wac-timeline-grid" d="M${x(time)},${chart.top - 4}V${axis - 5}"/>
      <text x="${x(time)}" y="${axis + 10}" text-anchor="middle">${numberFormat.format(time)}</text>`;
  }).join("");
  const initial = witness.initial.map((state, index) => [
    state.processReady > 0 ? bar({start: 0, end: state.processReady}, index + 1, "wac-process", "上周期剩余加工") : "",
    state.cleanUntil > 0 ? bar({start: 0, end: state.cleanUntil}, index + 1, "wac-clean", "上周期剩余清洁") : "",
  ].join("")).join("");
  const robot = witness.actions.map(action => {
    const actionLabel = action.kind === "travel" ? `${action.source} → ${action.station}` : `${action.station} ${action.kind === "pick" ? "取片" : "放片"}`;
    return bar(action, 0, "wac-robot", actionLabel);
  }).join("");
  const processes = witness.processes.map(span => bar(span, span.pm + 1, "wac-process", "加工")).join("");
  const cleans = witness.cleans.map(span => bar(span, span.pm + 1, "wac-clean", "WAC")).join("");
  return `<figure class="wac-timeline">
    <div class="study-table-scroll"><svg viewBox="0 0 ${chart.width} ${axis + chart.axisHeight}" role="img" aria-label="一个周期内的真空机械手动作、各腔加工与 WAC 清洁，横轴单位为秒">
      ${marks}${lanes.map((label, index) => `<text x="14" y="${y(index) + 11}">${label}</text>`).join("")}
      ${initial}${robot}${processes}${cleans}
    </svg></div>
    <figcaption><span class="wac-robot-key">机械手动作</span><span class="wac-process-key">加工</span><span class="wac-clean-key">WAC 清洁</span><span>空白表示等待或空闲</span></figcaption>
  </figure>`;
}

/** 展开候选周期的补片次数、动作顺序和回放证据。 */
function renderCycleWitness(cycle: CleaningCycle, title: string, open: boolean): string {
  const actions = cycle.services.map((service, index) => {
    const operation = service.kind === "unload" ? "只卸片，启动 WAC" : service.kind === "refill" ? "补回生片" : service.due ? "换片，原地等 WAC" : "正常换片";
    return `<tr><td>${numberFormat.format(cycle.serviceStartSeconds[index])}</td><td>PM${service.pm + 1}</td><td>${operation}</td></tr>`;
  }).join("");
  const source = cycle.sources[0];
  const validation = cycle.validation;
  const selectedChambers = source?.phases.flatMap((_, index) => source.skipMask & (1 << index) ? [`PM${index + 1}`] : []);
  const selection = source?.delayUnloads >= 0 ? `此候选允许 ${selectedChambers.join("、")} 在到期时跳过补片，并将补回门槛设为再出片 ${source.delayUnloads} 次。在制片已全部离腔时可提前补回。` : "";
  return `<details class="wac-witness"${open ? " open" : ""}>
    <summary>${title}</summary>
    <p>本周期跳过 ${numberFormat.format(cycle.suppressedRefills)} 次，补回 ${numberFormat.format(cycle.refillCount)} 次，原地等清洁 ${numberFormat.format(cycle.waitingCleanSwaps)} 次。${selection}</p>
    ${renderTimeline(cycle)}
    <details class="wac-action-list">
      <summary>查看服务顺序与回放证据</summary>
      <p>${validation.valid ? "回放通过" : "回放未通过"}。检查 ${numberFormat.format(validation.checkedActions)} 个机械手动作和 ${numberFormat.format(validation.checkedBoundaries.length)} 次周期边界。</p>
      <div class="study-table-scroll"><table class="study-table">
        <thead><tr><th scope="col">从 B 开始（秒）</th><th scope="col">目标腔</th><th scope="col">当次服务</th></tr></thead>
        <tbody>${actions}</tbody>
      </table></div>
    </details>
  </details>`;
}

/** 将服务返回的三种腔数渲染为对比表和带转义的计算边界。 */
export function renderVacuumCleaningComparison(study: CleaningStudy): string {
  const parameterSummary = PARAMETERS.map(field => `${field.label} ${numberFormat.format(study.parameters[field.name])}`).join("，");
  const rows = study.rows.map(row => `
    <tr>
      <th scope="row">${numberFormat.format(row.chambers)}</th>
      <td>${numberFormat.format(row.baselineWph)}</td>
      <td>${numberFormat.format(row.bestWph)}${row.enumeration.complete ? "" : "（本次搜索）"}</td>
      <td>${numberFormat.format(row.resourceUpperWph)}</td>
      <td>${numberFormat.format(row.improvementPercent)}%</td>
    </tr>`).join("");
  return `
    <p class="wac-parameters">${parameterSummary}</p>
    <div class="study-table-scroll">
      <table class="study-table">
        <caption>同一加工与清洁参数下的产能对比（片/小时）</caption>
        <thead><tr>
          <th scope="col">并行腔数</th>
          <th scope="col">立即补片并等清洁</th>
          <th scope="col">允许跳过补片的族内最佳</th>
          <th scope="col">乐观资源上界</th>
          <th scope="col">相对基线改善</th>
        </tr></thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
    <div class="wac-cycle-view">
      <label class="wac-cycle-picker">查看周期<select aria-label="查看周期">${study.rows.map(row => `
        <option value="${escapeHtml(row.chambers)}"${row.chambers === 2 ? " selected" : ""}>${numberFormat.format(row.chambers)} 个并行腔</option>`).join("")}</select></label>
      <div class="wac-cycle-details"></div>
    </div>
    <details class="wac-scope">
      <summary>计算边界</summary>
      <ul>${study.scope.map(item => `<li>${escapeHtml(item)}</li>`).join("")}</ul>
    </details>`;
}

/** 将对比表接到页面，并按所选腔数展示已有的周期见证。 */
function renderComparison(container: HTMLElement, study: CleaningStudy): void {
  container.innerHTML = renderVacuumCleaningComparison(study);
  const picker = container.querySelector<HTMLSelectElement>("select")!;
  const details = container.querySelector<HTMLElement>(".wac-cycle-details")!;

  /** 切换并行腔数只刷新已返回的周期结果。 */
  function showCycle(): void {
    const row = study.rows.find(item => item.chambers === Number(picker.value))!;
    const {attempted, uniqueWords, complete, exhaustivePhases} = row.enumeration;
    const searchState = complete ? "本次候选枚举完成" : "本次候选枚举未完成";
    const phaseCoverage = exhaustivePhases ? "覆盖该族规定的计数相位" : "仅覆盖选定的计数相位";
    details.innerHTML = `
      <dl class="wac-cycle-summary">
        <div><dt>立即补片并等清洁</dt><dd>${cycleSummary(row.baseline)}</dd></div>
        <div><dt>跳过补片后补回的候选族</dt><dd>${cycleSummary(row.best)}</dd></div>
      </dl>
      <p class="wac-search-note">${searchState}，${phaseCoverage}。检查 ${numberFormat.format(attempted)} 组参数，得到 ${numberFormat.format(uniqueWords)} 个不同动作序列。</p>
      ${renderCycleWitness(row.best, "查看族内最佳周期", true)}
      ${renderCycleWitness(row.baseline, "查看立即补片的基线周期", false)}`;
  }
  picker.addEventListener("change", showCycle);
  showCycle();
}

/** 创建按提交执行的查询表单。编辑参数时撤下旧结果，晚到的响应不更新当前页面。 */
export function createVacuumCleaningQuery(): HTMLElement {
  const panel = document.createElement("section");
  panel.className = "wac-query";
  panel.setAttribute("aria-label", "周期清洁产能对比");
  panel.innerHTML = `
    <form class="wac-form">
      <div class="wac-fields">${PARAMETERS.map(field => `
        <label>${field.label}<input name="${field.name}" type="number" required step="1"
          value="${field.value}" min="${field.min}" max="${field.max}"></label>`).join("")}
      </div>
      <button class="btn" type="submit">计算周期</button>
    </form>
    <p class="wac-status" role="status"></p>
    <p class="wac-error" role="alert" hidden></p>
    <div class="wac-results" hidden></div>`;
  const form = panel.querySelector<HTMLFormElement>("form")!;
  const submit = panel.querySelector<HTMLButtonElement>('button[type="submit"]')!;
  const status = panel.querySelector<HTMLElement>(".wac-status")!;
  const error = panel.querySelector<HTMLElement>(".wac-error")!;
  const results = panel.querySelector<HTMLElement>(".wac-results")!;
  let sequence = 0;
  let pending: AbortController | undefined;

  form.addEventListener("input", () => {
    sequence += 1;
    pending?.abort();
    pending = undefined;
    submit.disabled = false;
    error.hidden = true;
    results.hidden = true;
    status.textContent = "参数已修改，点击计算周期查看结果。";
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled || !form.reportValidity()) return;
    const search = new URLSearchParams();
    const input = new FormData(form);
    for (const field of PARAMETERS) search.set(field.name, String(Number(input.get(field.name))));
    const current = ++sequence;
    const controller = new AbortController();
    pending = controller;
    submit.disabled = true;
    results.hidden = true;
    error.hidden = true;
    status.textContent = "正在计算三个并行腔数的周期…";
    try {
      const study = await requestJson(`${STUDY_ENDPOINT}?${search}`, {signal: controller.signal, cache: "no-store"}) as CleaningStudy;
      if (current !== sequence) return;
      if (!study.parameters || study.rows?.length !== 3 || !Array.isArray(study.scope)) throw new Error("服务未返回完整的周期对比。");
      renderComparison(results, study);
      results.hidden = false;
      status.textContent = "已计算周期对比。";
    } catch (reason) {
      if (current !== sequence) return;
      status.textContent = "";
      error.textContent = reason instanceof Error ? reason.message : "周期计算失败，请重试。";
      error.hidden = false;
    } finally {
      if (current === sequence) {
        pending = undefined;
        submit.disabled = false;
      }
    }
  });
  return panel;
}

/** 初始化空的专题宿主，从文档服务读取正文与目录，失败时保留重试入口。 */
export function initializeVacuumCleaningStudy(root: HTMLElement): void {
  if (initializedRoots.has(root)) return;
  initializedRoots.add(root);
  root.innerHTML = `
    <div class="wac-reading-layout">
      <article class="capacity-study wac-study">
        <p class="wac-load-status" role="status"></p>
        <button class="btn wac-retry" type="button" hidden>重新读取研究页</button>
        <div class="wac-article"></div>
      </article>
      <nav class="wac-contents" aria-label="WAC 研究页目录"></nav>
    </div>`;
  const article = root.querySelector<HTMLElement>(".wac-article")!;
  const status = root.querySelector<HTMLElement>(".wac-load-status")!;
  const retry = root.querySelector<HTMLButtonElement>(".wac-retry")!;
  const contents = root.querySelector<HTMLElement>(".wac-contents")!;

  /** 使用现有 Markdown 渲染器生成正文，并在对比章节加入查询表单。 */
  async function load(): Promise<void> {
    retry.hidden = true;
    status.textContent = "正在读取研究正文…";
    try {
      const response = await requestJson("/api/documentation");
      const page = response.document?.pages?.find((item: {slug: string}) => item.slug === STUDY_SLUG);
      if (!page) throw new Error("文档目录中尚未找到 WAC 研究页，请检查文档仓库后重试。");
      const rendered = renderDocumentationMarkdown(page.markdown);
      article.innerHTML = rendered.html;
      article.querySelectorAll<HTMLAnchorElement>('a[href^="#documentation/"]').forEach(link => {
        link.setAttribute("href", `/documentation.html${link.getAttribute("href")}`);
        link.target = "_blank";
        link.rel = "noopener";
      });
      const heading = Array.from(article.querySelectorAll("h2")).find(item => item.textContent === QUERY_HEADING);
      const paragraph = heading?.nextElementSibling;
      const anchor = paragraph?.tagName === "P" ? paragraph : heading;
      const query = createVacuumCleaningQuery();
      if (anchor) anchor.insertAdjacentElement("afterend", query);
      else article.append(query);
      contents.innerHTML = rendered.headings.filter(heading => heading.level === 2)
        .map(heading => `<a href="#${escapeHtml(heading.id)}">${escapeHtml(heading.text)}</a>`).join("");
      status.textContent = "";
    } catch (reason) {
      status.textContent = reason instanceof Error ? reason.message : "研究页读取失败。";
      retry.hidden = false;
    }
  }

  retry.addEventListener("click", () => void load());
  void load();
}
