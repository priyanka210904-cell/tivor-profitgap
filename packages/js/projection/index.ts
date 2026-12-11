// @tivor/projection: the browser twin of the projection evaluator (10-TIVOR-SOLUTIONS §5.3; CLAUDE.md §9.2 item 120).
// One safe formula language, exact decimals (34 significant digits, ROUND_HALF_EVEN per operation), display rounding
// half up. Identical results to pg.prescribe.projection (development-and-testing/tests/ui/projection.test.mjs, ST-05).
export { Dec, canon, PRECISION } from "./decimal.ts";
export { ProjectionError, parse, evaluate, names, run, emptyScope, MAX_DEPTH, MAX_LENGTH } from "./formula.ts";
export type { Node, Scope } from "./formula.ts";
export { display, MINUS } from "./format.ts";
export { compute, scenarioValues } from "./compute.ts";
export type { ProjectionSpec, ProjectionResult, OutputRow, OutputSpec, LeverRange, Curve } from "./compute.ts";
