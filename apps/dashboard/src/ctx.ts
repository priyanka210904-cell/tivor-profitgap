// What every block renderer is handed: the served files, the period being shown and the shell's callbacks.

import type { FigureIndex, Period, ProvIndex } from "./data.ts";
import type { Figure, Loaded, Spec } from "./types.ts";

export type Ctx = {
  loaded: Loaded;
  spec: Spec;
  figures: FigureIndex;
  prov: ProvIndex;
  periods: Period[];
  /** The period the page shows now; the spec's main period first. */
  period: string;
  main: string;
  /** Opens "where this number came from" for a figure (the drawer). */
  openFigure: (f: Figure, opener: HTMLElement) => void;
  /** Switches the shown period (redraws the page). */
  setPeriod: (id: string) => void;
  /** The Tivor logo (ui-kit); absent in unit tests. */
  logo?: () => Element;
};
