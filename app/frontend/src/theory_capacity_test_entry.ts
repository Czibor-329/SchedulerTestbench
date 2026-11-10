/** 仅供前端 Node 测试从当前 TypeScript 源码导出理论产能页签的纯函数与控制器。 */
export {cycleDiagramEdges, renderCycleDiagram, renderCompactDerivation} from "./theory_capacity_cycle_diagram";
export {
  processSecondsAtPosition,
  renderTeachingDerivation,
  renderBatchDerivation,
  CHART_HEIGHT,
  CHART_PALETTE,
  CHART_WIDTH,
  DEFAULT_SCAN_WINDOW,
  EMPTY_FILTERS,
  buildChartCurves,
  chartPlotBox,
  chartWindowForCurves,
  cleanTypeLabel,
  cleanTypesLabel,
  createTheoryCapacityView,
  curveColor,
  dataToPixel,
  escapeHtml,
  filterQuery,
  formatCapacity,
  formatSeconds,
  groupRouteNames,
  groupTitle,
  limitingKindLabel,
  lockModeLabel,
  nearestChartSample,
  niceTicks,
  pixelToData,
  pointsForRoute,
  renderInteractionChart,
  routeIndexOptions,
  routeKindLabel,
  routeStatusClass,
  routeStatusLabel,
} from "./theory_capacity_view";

export {cycleDiagramLayout, cycleEdgeGeometry} from "./theory_capacity_cycle_layout";
export {createLoadlockCapacityStudy, renderLoadlockStudyRows} from "./loadlock_capacity_study";
export {calculateVacuumCapacity, buildVacuumWitness, VACUUM_ROUTES} from "./vacuum_capacity_model";
export {renderVacuumCurve} from "./vacuum_capacity_study";
export {createVacuumCleaningQuery, renderVacuumCleaningComparison} from "./vacuum_cleaning_study";
