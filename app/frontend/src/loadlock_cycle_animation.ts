/** R 原锁轮换的单腔示意动画。按移位、取片、放片插值绘制机械手和晶圆，不使用实机计时。 */
type Point = readonly [number, number];
type Pose = Record<string, Point>;
type Step = {at: number; pose: Pose; action: string};

const HOME: Point = [320, 178];
const LOCK_ONE: Point = [115, 224];
const LOCK_TWO: Point = [525, 224];
const PM_ONE: Point = [320, 54];
const HAND_OFFSET = 18;
const MOVE_MS = 950;
const TRANSFER_MS = 650;
const WAIT_MS = 650;
const INITIAL = "机械手带着成品 2，准备到锁 1 换片。";

/** 由四次换片生成路径。每次用空手位先取旧片，再用另一手位放入带来的片。 */
function cycleSteps(): Step[] {
  const handSlot = ([x, y]: Point, slot: number): Point => [x + (slot === 0 ? -HAND_OFFSET : HAND_OFFSET), y];
  let hand = HOME;
  let pose: Pose = {hand, w1: PM_ONE, w2: handSlot(hand, 0), w3: LOCK_ONE, w4: LOCK_TWO};
  const steps: Step[] = [{at: 0, pose, action: INITIAL}];
  const add = (ms: number, action: string, positions: Pose = {}) => {
    pose = {...pose, ...positions};
    steps.push({at: steps.at(-1)!.at + ms, pose, action});
  };

  // 两轮交替访问锁 1 和锁 2；每次换片后，新取的晶圆留在机械手上。
  const exchanges = [
    {name: "锁 1", station: LOCK_ONE, dock: [190, 224], pick: 3, put: 2, job: "把成品送回真空锁"},
    {name: "PM1", station: PM_ONE, dock: [320, 124], pick: 1, put: 3, job: "给加工腔换片"},
    {name: "锁 2", station: LOCK_TWO, dock: [450, 224], pick: 4, put: 1, job: "把成品送回真空锁"},
    {name: "PM1", station: PM_ONE, dock: [320, 124], pick: 3, put: 4, job: "给加工腔换片"},
  ] as const;
  let slot = 0;
  for (const item of exchanges) {
    const {name, station, dock, pick, put, job} = item;
    const atChamber = name === "PM1";
    hand = dock;
    add(MOVE_MS, `前往 ${name}，${job}。`, {hand, [`w${put}`]: handSlot(hand, slot)});
    const pickAction = atChamber ? `从 PM1 取出成品 ${pick}，腾出加工位置。` :
      `从${name}取出生片 ${pick}，腾出位置接成品。`;
    const placeAction = atChamber ? `把生片 ${put} 放入 PM1，开始加工。` :
      `把成品 ${put} 放入${name}，留给大气侧取走。`;
    add(TRANSFER_MS, pickAction, {[`w${pick}`]: handSlot(hand, 1 - slot)});
    add(TRANSFER_MS, placeAction, {[`w${put}`]: station});
    slot = 1 - slot;
    if (put === 3) add(WAIT_MS, "晶圆 3 留在 PM1 加工，机械手下一轮去锁 2 换片。");
  }
  add(WAIT_MS, "两轮结束。锁 1 准备好后，机械手带着成品 3 回锁 1 换片。");
  return steps;
}

/** 绑定可播放、暂停和重播的真空侧示意；离开页签时由宿主暂停。 */
export function bindLoadlockCycleAnimation(root: HTMLElement, signal: AbortSignal) {
  const button = root.querySelector<HTMLButtonElement>("#studyPlay");
  const diagram = root.querySelector<SVGSVGElement>("#studyMotion");
  const description = root.querySelector<HTMLElement>("#studyAction");
  if (!button || !diagram || !description) return {pause() {}};

  const steps = cycleSteps();
  const duration = steps.at(-1)!.at;
  const parts = Array.from(diagram.querySelectorAll<SVGGElement>("[data-cycle-part]"));
  let elapsed = 0;
  let previous: number | undefined;
  let frame: number | undefined;

  /** 只在动作改变时更新说明；各晶圆及手位始终按同一时钟插值。 */
  function paint() {
    const index = steps.findIndex(step => step.at >= elapsed);
    const end = steps[index], start = steps[Math.max(0, index - 1)];
    const t = end === start ? 0 : (elapsed - start.at) / (end.at - start.at);
    const progress = t * t * (3 - 2 * t);
    for (const part of parts) {
      const name = part.dataset.cyclePart!;
      const [x, y] = start.pose[name], [endX, endY] = end.pose[name];
      part.setAttribute("transform", `translate(${x + (endX - x) * progress} ${y + (endY - y) * progress})`);
    }
    if (description!.textContent !== end.action) description!.textContent = end.action;
  }

  /** 暂停时保留当前位置；播完后下一次从初态重播。 */
  function pause() {
    if (frame !== undefined) cancelAnimationFrame(frame);
    frame = previous = undefined;
    button!.textContent = elapsed === duration ? "重播" : elapsed === 0 ? "播放" : "继续播放";
  }

  /** 推进一步连续动画，页面恢复可见时避免按隐藏时长跳过动作。 */
  function tick(now: number) {
    if (previous !== undefined && !document.hidden) elapsed = Math.min(duration, elapsed + Math.min(now - previous, 50));
    previous = now;
    paint();
    if (elapsed === duration) pause();
    else frame = requestAnimationFrame(tick);
  }

  button.addEventListener("click", () => {
    if (frame !== undefined) { pause(); return; }
    if (elapsed === duration) { elapsed = 0; paint(); }
    button.textContent = "暂停";
    frame = requestAnimationFrame(tick);
  }, {signal});
  paint();
  return {pause};
}
