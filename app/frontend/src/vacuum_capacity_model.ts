/**
 * 双臂真空侧无清洁研究模型：计算均匀转位、同工序等速单槽 PM 的固定正向换片循环。
 * 输入均为秒；输出秒/片与物理片/小时。边界站无限供片，真空侧取放仍计时。
 * 不读取设备、不执行生产调度；任意策略资源上界与可构造的模板产能分别返回。
 */
export type VacuumRoute = "single" | "parallel" | "serial" | "mixed";

export interface VacuumParameters {
  route: VacuumRoute;
  firstProcess: number;
  secondProcess: number;
  handling: number;
  travel: number;
}

export const VACUUM_ROUTES: Record<VacuumRoute, {name: string; path: string; chambers: number[]}> = {
  single: {name: "单腔", path: "B → PM1 → B", chambers: [1]},
  parallel: {name: "并行", path: "B → (PM1 / PM2 / PM3) → B", chambers: [3]},
  serial: {name: "串行", path: "B → PM1 → PM2 → B", chambers: [1, 1]},
  mixed: {name: "混合", path: "B → PM1 → (PM2 / PM3) → B", chambers: [1, 2]},
};
const SECONDS_PER_HOUR = 3600;

/** 校验教学模型的计时范围，拒绝非有限数、负数与没有取放耗时的退化输入。 */
function validateParameters(parameters: VacuumParameters): void {
  if (!Object.hasOwn(VACUUM_ROUTES, parameters.route)) throw new Error("请选择四种受支持路线之一。");
  for (const [name, value] of Object.entries(parameters)) {
    if (name === "route") continue;
    if (typeof value !== "number" || !Number.isFinite(value) || value < 0) {
      throw new Error("时间必须为有限的非负秒数。");
    }
  }
  if (!(parameters.handling > 0)) throw new Error("一次取或放的时间必须大于 0。");
}

/**
 * 计算指定路线的固定循环及宽松资源界，无副作用。
 * 等间隔发轮可达到 period；upperWph 忽略所有转位，仅在两界相等时证明本模型最优。
 */
export function calculateVacuumCapacity(parameters: VacuumParameters) {
  validateParameters(parameters);
  const {route, firstProcess, secondProcess, handling, travel} = parameters;
  const chambers = VACUUM_ROUTES[route].chambers;
  const process = chambers.map((_, index) => index === 0 ? firstProcess : secondProcess);
  const swap = 2 * handling;
  const robotRound = (chambers.length + 1) * (swap + travel);
  const handlingWork = (chambers.length + 1) * swap;
  const chamberIntervals = chambers.map((count, index) => (process[index] + swap) / count);
  const period = Math.max(robotRound, ...chamberIntervals);
  const lowerPeriod = Math.max(handlingWork, ...chamberIntervals);
  const tolerance = 1e-9 * Math.max(1, period);
  const limiting = [
    ...(Math.abs(period - robotRound) <= tolerance ? ["机械手搬运"] : []),
    ...chamberIntervals.flatMap((value, index) => Math.abs(period - value) <= tolerance ? [`第 ${index + 1} 工序`] : []),
  ];
  return {
    chambers, process, swap, robotRound, handlingWork, chamberIntervals, period, lowerPeriod,
    wph: SECONDS_PER_HOUR / period,
    upperWph: SECONDS_PER_HOUR / lowerPeriod,
    provenOptimal: Math.abs(period - lowerPeriod) <= tolerance,
    limiting,
  };
}

/**
 * 构造从稳态起点发出的均匀循环见证，供轨迹校验与展示使用。
 * 每个服务段先取旧片再放新片，边界站反向；工艺从 PM 服务结束开始。
 * 返回的是教学模型时间线，不是生产 MoveList，也不包含冷启动填腔。
 */
export function buildVacuumWitness(parameters: VacuumParameters, rounds: number) {
  if (!Number.isSafeInteger(rounds) || rounds < 1 || rounds > 10000) throw new Error("见证轮数须为 1 至 10000 的整数。");
  const result = calculateVacuumCapacity(parameters);
  const stride = result.swap + parameters.travel;
  return Array.from({length: rounds}, (_, round) => ({
    round,
    start: round * result.period,
    finish: round * result.period + result.robotRound,
    services: [
      {station: "B", stage: 0, start: round * result.period, end: round * result.period + result.swap, ready: 0},
      ...result.chambers.map((count, index) => {
        const start = round * result.period + (index + 1) * stride;
        return {station: `S${index + 1}-PM${round % count + 1}`, stage: index + 1,
          start, end: start + result.swap, ready: start + result.swap + result.process[index]};
      }),
    ],
  }));
}
