/**
 * 加工与清洁研究页：从唯一文档仓库加载正文，嵌入无清洁双臂模型的交互算例。
 * 正文通过既有安全 Markdown 渲染器显示；计算仅为教学模型，不读取或修改设备和测试。
 */
import {requestJson} from "./api_client";
import {renderDocumentationMarkdown} from "./documentation_view";
import {escapeHtml} from "./theory_capacity_view";
import {calculateVacuumCapacity, VACUUM_ROUTES, type VacuumParameters, type VacuumRoute} from "./vacuum_capacity_model";

const STUDY_SLUG = "algorithm-vacuum-cleaning-capacity";
const CALCULATOR_HEADING = "改变加工时间会发生什么";
const CHART = {width: 800, height: 320, left: 66, right: 22, top: 24, bottom: 52};
const SCAN_MAX_SECONDS = 240;
const SCAN_STEP_SECONDS = 2;
const initializedRoots = new WeakSet<HTMLElement>();
/** 将计算值以两位小数展示，保留原始数值用于曲线与判定。 */
const format = (value: number) => value.toFixed(2);

/** 在同一加工时间横轴上绘制所选模板产能和资源上界，虚线始终代表上界。 */
export function renderVacuumCurve(parameters: VacuumParameters, linked: boolean): string {
  const samples = Array.from({length: SCAN_MAX_SECONDS / SCAN_STEP_SECONDS + 1}, (_, index) => {
    const firstProcess = index * SCAN_STEP_SECONDS;
    return {x: firstProcess, ...calculateVacuumCapacity({...parameters, firstProcess,
      secondProcess: linked ? firstProcess : parameters.secondProcess})};
  });
  const current = calculateVacuumCapacity(parameters);
  const maximum = Math.max(...samples.map(point => point.upperWph)) * 1.08;
  const x = (value: number) => CHART.left + value / SCAN_MAX_SECONDS * (CHART.width - CHART.left - CHART.right);
  const y = (value: number) => CHART.height - CHART.bottom - value / maximum * (CHART.height - CHART.top - CHART.bottom);
  const path = (field: "wph" | "upperWph") => samples.map((point, index) => `${index ? "L" : "M"}${x(point.x).toFixed(2)},${y(point[field]).toFixed(2)}`).join(" ");
  const ticks = Array.from({length: 5}, (_, index) => {
    const value = maximum * index / 4;
    const seconds = SCAN_MAX_SECONDS * index / 4;
    return `<path class="vacuum-grid" d="M${CHART.left},${y(value)}H${CHART.width - CHART.right}"/>
      <text x="${CHART.left - 8}" y="${y(value) + 5}" text-anchor="end">${value.toFixed(0)}</text>
      <text x="${x(seconds)}" y="${CHART.height - CHART.bottom + 24}" text-anchor="middle">${seconds}</text>`;
  }).join("");
  return `<svg viewBox="0 0 ${CHART.width} ${CHART.height}" role="img" aria-label="${escapeHtml(VACUUM_ROUTES[parameters.route].name)}路线：实线为固定换片循环产能，虚线为忽略转位的资源上界。当前为 ${format(current.wph)} 与 ${format(current.upperWph)} 片每小时。">
    ${ticks}<text x="8" y="16">片/小时</text>
    <path class="vacuum-upper" d="${path("upperWph")}"/><path class="vacuum-rate" d="${path("wph")}"/>
    <path class="vacuum-marker" d="M${x(parameters.firstProcess)},${CHART.top}V${CHART.height - CHART.bottom}"/>
    <circle class="vacuum-point" cx="${x(parameters.firstProcess)}" cy="${y(current.wph)}" r="5"/>
    <text x="${CHART.width / 2}" y="${CHART.height - 8}" text-anchor="middle">${linked ? "各工序加工时间" : "第一工序加工时间"}（秒）</text>
  </svg>`;
}

/** 创建算例控件，参数只存在于当前页面；错误时隐藏过期结果。 */
function createCalculator(): HTMLElement {
  const container = document.createElement("section");
  container.id = "vacuumCalculator";
  container.className = "vacuum-calculator";
  container.setAttribute("aria-label", "无清洁产能算例");
  container.innerHTML = `<p>这里使用统一的教学计时。选择路线查看曲线，表格同时比较四种路线；所有结果均为无清洁、单槽加工腔。</p>
    <div class="vacuum-controls">
      <label>曲线路线<select id="vacuumRoute" aria-label="曲线路线">${Object.entries(VACUUM_ROUTES).map(([key, value]) => `<option value="${key}">${value.name}</option>`).join("")}</select></label>
      <label>一次取或放 a（秒）<input id="vacuumHandling" type="number" min="0.1" max="120" step="0.1" value="2"></label>
      <label>两站转位 d（秒）<input id="vacuumTravel" type="number" min="0" max="120" step="0.1" value="2"></label>
      <label>第一工序 p₁（秒）<input id="vacuumFirst" type="number" min="0" max="240" step="1" value="40"></label>
      <label>第二工序 p₂（秒）<input id="vacuumSecond" type="number" min="0" max="600" step="1" value="40" disabled></label>
    </div>
    <label class="vacuum-linked"><input id="vacuumLinked" type="checkbox" checked> 第二工序与第一工序使用相同加工时间</label>
    <label class="vacuum-slider">调节第一工序加工时间<input id="vacuumSlider" type="range" min="0" max="240" step="1" value="40"></label>
    <p id="vacuumError" role="alert" hidden></p>
    <div id="vacuumResults">
      <p id="vacuumPath"></p><div id="vacuumChart"></div>
      <p class="vacuum-legend"><span>━━ 固定换片循环</span><span>┄┄ 忽略转位的资源上界</span></p>
      <p id="vacuumCalculation" role="status" aria-live="polite"></p>
      <div class="study-table-scroll"><table class="study-table"><caption>相同取放、转位与各工序计时下的四种路线</caption><thead><tr><th scope="col">路线</th><th scope="col">一圈搬运<br>秒/片</th><th scope="col">循环节拍<br>秒/片</th><th scope="col">循环产能<br>片/小时</th><th scope="col">资源上界<br>片/小时</th></tr></thead><tbody id="vacuumComparison"></tbody></table></div>
      <p>单腔和并行每片只做第一工序；串行和混合每片做两道工序。表格比较节拍，不能据此判断不同总加工工作量的设备谁更优。双臂容量为 2，每轮稳态产出仍为一片。</p>
    </div>`;
  const get = <T extends HTMLElement>(id: string) => container.querySelector<T>(`#${id}`)!;
  const first = get<HTMLInputElement>("vacuumFirst");
  const second = get<HTMLInputElement>("vacuumSecond");
  const linked = get<HTMLInputElement>("vacuumLinked");
  const slider = get<HTMLInputElement>("vacuumSlider");

  /** 同步联动参数，重新计算曲线与四路线对照；不触发任何服务端调度。 */
  function render(): void {
    const error = get("vacuumError");
    const results = get("vacuumResults");
    second.disabled = linked.checked;
    if (linked.checked) second.value = first.value;
    try {
      for (const input of Array.from(container.querySelectorAll<HTMLInputElement>('input[type="number"]'))) {
        if (input.value.trim() === "" || !input.checkValidity()) throw new Error("请在输入框的有效范围内填写时间；取放时间必须大于 0。");
      }
      slider.value = first.value;
      const parameters: VacuumParameters = {
        route: get<HTMLSelectElement>("vacuumRoute").value as VacuumRoute,
        firstProcess: Number(first.value), secondProcess: Number(second.value),
        handling: Number(get<HTMLInputElement>("vacuumHandling").value),
        travel: Number(get<HTMLInputElement>("vacuumTravel").value),
      };
      const value = calculateVacuumCapacity(parameters);
      get("vacuumPath").textContent = `${VACUUM_ROUTES[parameters.route].path}。B 是始终可供片、可收片的真空边界站。`;
      get("vacuumChart").innerHTML = renderVacuumCurve(parameters, linked.checked);
      get("vacuumCalculation").textContent = `T = max(${[value.robotRound, ...value.chamberIntervals].map(format).join(", ")}) = ${format(value.period)} 秒/片；3600 ÷ ${format(value.period)} ≈ ${format(value.wph)} 片/小时。限制来自${value.limiting.join("和")}。${value.provenOptimal ? "循环已达到资源上界，在本文假设内证明最优。" : "循环与资源上界仍有间隙，当前计算没有证明最优。"}`;
      get("vacuumComparison").innerHTML = Object.entries(VACUUM_ROUTES).map(([route, definition]) => {
        const row = calculateVacuumCapacity({...parameters, route: route as VacuumRoute});
        return `<tr><th scope="row">${definition.name}</th><td>${format(row.robotRound)}</td><td>${format(row.period)}</td><td>${format(row.wph)}</td><td>${format(row.upperWph)}</td></tr>`;
      }).join("");
      error.hidden = true;
      results.hidden = false;
    } catch (reason) {
      error.textContent = reason instanceof Error ? reason.message : "参数无法计算。";
      error.hidden = false;
      results.hidden = true;
    }
  }
  container.addEventListener("input", event => {
    if (event.target === slider) first.value = slider.value;
    render();
  });
  render();
  return container;
}

/** 加载唯一 Markdown 正文并嵌入算例；提供失败重试，保留正常页面切换。 */
export function initializeVacuumCapacityStudy(root: HTMLElement): void {
  if (initializedRoots.has(root)) return;
  initializedRoots.add(root);
  const status = root.querySelector<HTMLElement>("#vacuumStudyStatus")!;
  const retry = root.querySelector<HTMLButtonElement>("#vacuumStudyRetry")!;
  const article = root.querySelector<HTMLElement>("#vacuumStudyArticle")!;

  /** 单次读取文档源，安全渲染正文和章节目录，网络失败时允许重新读取。 */
  async function load(): Promise<void> {
    retry.hidden = true;
    status.textContent = "正在读取研究正文…";
    try {
      const response = await requestJson("/api/documentation");
      const page = response.document?.pages?.find((item: {slug: string}) => item.slug === STUDY_SLUG);
      if (!page) throw new Error("文档目录中尚未找到本研究页，请检查文档仓库后重试。");
      const rendered = renderDocumentationMarkdown(page.markdown);
      article.innerHTML = rendered.html;
      // 文档交叉引用打开独立阅读器，避免将研究页的路由当作文档路由。
      article.querySelectorAll<HTMLAnchorElement>('a[href^="#documentation/"]').forEach(link => {
        link.setAttribute("href", `/documentation.html${link.getAttribute("href")}`);
        link.target = "_blank";
        link.rel = "noopener";
      });
      const heading = Array.from(article.querySelectorAll("h2")).find(item => item.textContent === CALCULATOR_HEADING);
      const nextHeading = heading?.nextElementSibling;
      const calculator = createCalculator();
      if (nextHeading) article.insertBefore(calculator, nextHeading);
      else article.append(calculator);
      root.querySelector<HTMLElement>("#vacuumStudyContents")!.innerHTML = rendered.headings
        .filter(item => item.level === 2)
        .map(item => `<a href="#${escapeHtml(item.id)}">${escapeHtml(item.text)}</a>`).join("");
      status.textContent = "";
    } catch (reason) {
      status.textContent = reason instanceof Error ? reason.message : "研究页读取失败。";
      retry.hidden = false;
    }
  }
  retry.addEventListener("click", () => void load());
  void load();
}
