/** 真空锁上界介绍页：管理设备查询、结果表和 Cycle 示意动画的生命周期。 */
import {escapeHtml, formatCapacity, formatSeconds} from "./theory_capacity_view";
import {bindLoadlockCycleAnimation} from "./loadlock_cycle_animation";

interface BoundRow {
  code: string;
  batch: number;
  status: string;
  reason?: string;
  upper_wph?: number;
  limiting_channels?: number[];
}

interface Channel {
  number: number;
  name: string;
  capacity: number;
  pump: number;
  vent: number;
  inbound: number;
  outbound: number;
}

export interface StudyResult {
  rows: BoundRow[];
  members_per_unit: number;
  channels: Channel[];
}

interface StudyOptions {
  root: HTMLElement;
  listDevices(): Promise<Array<{id: string; name: string}>>;
  requestStudy(deviceId: string): Promise<StudyResult>;
  syncSelect?(select: HTMLSelectElement): void;
}

/** 将接口中的选锁代号拆成页面使用的策略和参数。 */
function describeLockConfiguration(code: string) {
  const fixed = /^F(\d+)$/.exec(code);
  if (fixed) return {strategy: "F 固定同锁", configuration: `锁 ${fixed[1]}`};
  const dedicated = /^D(\d+)→(\d+)$/.exec(code);
  if (dedicated) return {strategy: "D 固定分工", configuration: `锁 ${dedicated[1]} 进，锁 ${dedicated[2]} 出`};
  const alternating = /^X(\d+)\/(\d+)$/.exec(code);
  if (alternating) return {strategy: "R、X 两种轮换", configuration: `锁 ${alternating[1]} 与锁 ${alternating[2]}`};
  return {strategy: code, configuration: "—"};
}

/** 按策略合并表头，保留每组的锁参数和各批量的上界或不可用原因。 */
export function renderLoadlockStudyRows(rows: BoundRow[]): string {
  const groups = new Map<string, Array<{row: BoundRow; configuration: string}>>();
  for (const row of rows) {
    const {strategy, configuration} = describeLockConfiguration(row.code);
    const group = groups.get(strategy) ?? [];
    group.push({row, configuration});
    groups.set(strategy, group);
  }
  return Array.from(groups, ([strategy, group]) => group.map(({row, configuration}, index) => {
    const heading = index === 0 ? `<th rowspan="${group.length}">${escapeHtml(strategy)}</th>` : "";
    return `<tr>${heading}<th scope="row">${escapeHtml(configuration)}</th>
      <td>${row.batch}</td><td>${escapeHtml(row.limiting_channels?.join("、") ?? "—")}</td>
      <td>${row.status === "bounded" ? formatCapacity(row.upper_wph) : escapeHtml(row.reason ?? "—")}</td></tr>`;
  }).join("")).join("");
}

/** 用查询返回的数值解释差异，避免把某台设备的排序套用到其他设备。 */
function explainLoadlockStudy({rows, channels}: StudyResult): string[] {
  const paragraphs: string[] = [];
  const finiteRows = rows.filter((row): row is BoundRow & {upper_wph: number} =>
    row.status === "bounded" && typeof row.upper_wph === "number" && Number.isFinite(row.upper_wph));
  const find = (code: string, batch = 1) => finiteRows.find(row => row.code === code && row.batch === batch);
  const rate = (value: number) => `${formatCapacity(value)} 片/小时`;
  const [left, right] = channels;
  const fixedLeft = left && find(`F${left.number}`);
  const fixedRight = right && find(`F${right.number}`);
  const alternating = left && right && find(`X${left.number}/${right.number}`);
  const dedicated = left && right && find(`D${left.number}→${right.number}`);

  if (fixedLeft && fixedRight && alternating) {
    const bestFixed = Math.max(fixedLeft.upper_wph, fixedRight.upper_wph);
    const same = formatCapacity(alternating.upper_wph) === formatCapacity(bestFixed);
    const comparison = same ? "与较快的固定策略相同（按表中精度）" :
      alternating.upper_wph > bestFixed ? "比只用其中任一把锁都高" : "低于只用较快的锁";
    paragraphs.push(`每批一单元时，F 选锁 ${left.number} 和锁 ${right.number} 的上界分别为 ${formatCapacity(fixedLeft.upper_wph)} 和 ${rate(fixedRight.upper_wph)}。R 和 X 均为 ${rate(alternating.upper_wph)}，${comparison}。两把锁速度接近时，轮流分担批次可以提高上界。如果一把锁慢得多，快锁也不能多接一批来补上。`);
  }
  if (dedicated && alternating) {
    const [limiting] = dedicated.limiting_channels ?? [];
    const bottleneck = dedicated.limiting_channels?.length === 1
      ? `这组分工受锁 ${limiting} 的${limiting === left.number ? "进片" : "出片"}速度限制。` : "";
    paragraphs.push(`D 选锁 ${left.number} 进、锁 ${right.number} 出时，每批一单元的上界为 ${rate(dedicated.upper_wph)}。${bottleneck}R 和 X 的每把锁分别承担一半进片和一半出片。D 的入口承担全部进片，出口承担全部出片，两把锁每批都要抽气和充气。`);
  }
  const singleBatch = finiteRows.find(row => row.batch === 1 && find(row.code, 2));
  const doubleBatch = singleBatch && find(singleBatch.code, 2);
  if (singleBatch && doubleBatch) {
    const {strategy, configuration} = describeLockConfiguration(singleBatch.code);
    paragraphs.push(`以${strategy}（${configuration}）为例，每批从一单元改为两单元，上界从 ${rate(singleBatch.upper_wph)}变为 ${rate(doubleBatch.upper_wph)}。两单元共用一次抽气和一次充气，各自的取放时间仍要计入。`);
  } else if (rows.some(row => row.batch === 2 && row.status === "unsupported")) {
    paragraphs.push("表中标为“锁容量不足”的策略无法装满两单元，因而没有两单元切压的上界可供比较。");
  }
  return paragraphs;
}

/** 首次显示时加载目录，主动查询时取设备数据。切换设备后丢弃旧结果及在途响应。 */
export function createLoadlockCapacityStudy(options: StudyOptions) {
  const {root} = options;
  const element = <T extends HTMLElement>(id: string) => root.querySelector<T>(`#${id}`)!;
  const device = element<HTMLSelectElement>("theoryCapacityDevice");
  const apply = element<HTMLButtonElement>("theoryCapacityApply");
  const notice = element<HTMLElement>("theoryCapacityNotice");
  const results = element<HTMLElement>("studyResults");
  const abort = new AbortController();
  let animation: ReturnType<typeof bindLoadlockCycleAnimation> | undefined;
  let initialized = false;
  let destroyed = false;
  let generation = 0;

  /** 查询控件的忙碌状态与当前设备绑定。 */
  function setBusy(busy: boolean) {
    root.setAttribute("aria-busy", String(busy));
    apply.disabled = busy;
    apply.textContent = busy ? "查询中…" : "查询上界";
  }

  /** 查询并渲染当前设备的逐锁计时和策略上界。 */
  async function query() {
    const request = ++generation;
    results.hidden = true;
    notice.hidden = true;
    try {
      if (!device.value) throw new Error("当前没有可查询的设备");
      setBusy(true);
      const data = await options.requestStudy(device.value);
      if (request !== generation || destroyed) return;
      const name = device.selectedOptions?.[0]?.text;
      const names = data.channels.map(channel => `锁 ${channel.number} 为 ${channel.name}`).join("，");
      element("studyResultContext").textContent = `${name ? `当前设备为 ${name}。` : ""}${names}。每单元含 ${data.members_per_unit} 片晶圆。`;
      element("studyRows").innerHTML = renderLoadlockStudyRows(data.rows);
      element("studyTimingRows").innerHTML = data.channels.map(channel => `<tr><th scope="row">${channel.number}</th>
        <td>${escapeHtml(channel.name)}</td><td>${channel.capacity}</td>
        ${[channel.pump, channel.vent, channel.inbound, channel.outbound].map(value => `<td>${formatSeconds(value)}</td>`).join("")}</tr>`).join("");
      element("studyResultAnalysis").innerHTML = explainLoadlockStudy(data).map(paragraph => `<p>${escapeHtml(paragraph)}</p>`).join("");
      results.hidden = false;
    } catch (error) {
      if (request !== generation || destroyed) return;
      notice.textContent = error instanceof Error ? error.message : String(error);
      notice.hidden = false;
    } finally {
      if (request === generation && !destroyed) setBusy(false);
    }
  }

  /** 加载一次目录；离开页签时暂停动画，返回时保留动画位置。 */
  async function activate() {
    if (!root.classList.contains("active")) { animation?.pause(); return; }
    if (initialized) return;
    initialized = true;
    try {
      const devices = await options.listDevices();
      if (destroyed) return;
      device.replaceChildren(...devices.map(item => new Option(item.name, item.id)));
      options.syncSelect?.(device);
      if (!devices.length) { notice.textContent = "当前没有设备可查询。"; notice.hidden = false; }
    } catch (error) {
      if (destroyed) return;
      initialized = false;
      notice.textContent = String(error);
      notice.hidden = false;
    }
  }

  const observer = new MutationObserver(() => { void activate(); });
  return {
    /** 绑定设备选择、查询按钮和演示动画。 */
    initialize() {
      animation = bindLoadlockCycleAnimation(root, abort.signal);
      device.addEventListener("change", () => {
        options.syncSelect?.(device);
        generation++;
        results.hidden = true;
        notice.hidden = true;
        setBusy(false);
      }, {signal: abort.signal});
      apply.addEventListener("click", () => { void query(); }, {signal: abort.signal});
      observer.observe(root, {attributes: true, attributeFilter: ["class"]});
      void activate();
    },
    /** 解绑事件并阻止已销毁页面接受迟到响应。 */
    destroy() { destroyed = true; generation++; animation?.pause(); abort.abort(); observer.disconnect(); },
  };
}
