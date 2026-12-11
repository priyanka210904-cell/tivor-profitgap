// The industry motif of 09 §8 (CLAUDE.md §9.2 item 115 (5)): a pattern in the header band and as the hero card's corner
// texture, and a line glyph beside the pack label; nowhere else, so patterns inside charts stay readable. Greys only.
// Generated from development-and-testing/design/dashboards/assets/modules.js (GLYPHS, PATTERNS); the names are the
// pack's look.motif.pattern_drawn_as and glyph_drawn_as.

import { s, uid } from "./dom.ts";

type El = [string, Record<string, string>];

export const GLYPHS: Record<string, El[]> = {
 "ship": [
  [
   "path",
   {
    "d": "M3 15h18l-2.6 4.6H5.6z"
   }
  ],
  [
   "rect",
   {
    "x": "5.5",
    "y": "10",
    "width": "4",
    "height": "5"
   }
  ],
  [
   "rect",
   {
    "x": "9.5",
    "y": "10",
    "width": "4",
    "height": "5"
   }
  ],
  [
   "rect",
   {
    "x": "13.5",
    "y": "7",
    "width": "4",
    "height": "8"
   }
  ],
  [
   "path",
   {
    "d": "M2 21.5c1.4 0 1.4-.8 2.8-.8s1.4.8 2.8.8 1.4-.8 2.8-.8 1.4.8 2.8.8 1.4-.8 2.8-.8 1.4.8 2.8.8 1.4-.8 2.8-.8"
   }
  ]
 ],
 "spool": [
  [
   "path",
   {
    "d": "M5.5 3.5h13M5.5 20.5h13"
   }
  ],
  [
   "path",
   {
    "d": "M8 3.5v17M16 3.5v17"
   }
  ],
  [
   "path",
   {
    "d": "M8 7.5l8 2.5M8 11.5l8 2.5M8 15.5l8 2.5"
   }
  ],
  [
   "path",
   {
    "d": "M16 18c2.5.3 3.5 1.5 3.5 3"
   }
  ]
 ],
 "gear": [
  [
   "circle",
   {
    "cx": "12",
    "cy": "12",
    "r": "6"
   }
  ],
  [
   "circle",
   {
    "cx": "12",
    "cy": "12",
    "r": "2.4"
   }
  ],
  [
   "path",
   {
    "d": "M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"
   }
  ]
 ],
 "boxes": [
  [
   "rect",
   {
    "x": "3",
    "y": "12.5",
    "width": "8",
    "height": "8"
   }
  ],
  [
   "rect",
   {
    "x": "13",
    "y": "12.5",
    "width": "8",
    "height": "8"
   }
  ],
  [
   "rect",
   {
    "x": "8",
    "y": "4",
    "width": "8",
    "height": "8.5"
   }
  ],
  [
   "path",
   {
    "d": "M7 12.5v2.8M17 12.5v2.8M12 4v2.8"
   }
  ]
 ],
 "fork-knife": [
  [
   "path",
   {
    "d": "M6 3v5.5a2.5 2.5 0 0 0 5 0V3M8.5 3v18"
   }
  ],
  [
   "path",
   {
    "d": "M17 21V3c2.2 1.4 3 4.8 3 8.5h-3"
   }
  ]
 ],
 "bag": [
  [
   "path",
   {
    "d": "M5 8h14l-1.2 12.5H6.2z"
   }
  ],
  [
   "path",
   {
    "d": "M9 10V6.5a3 3 0 0 1 6 0V10"
   }
  ]
 ],
 "bed": [
  [
   "path",
   {
    "d": "M3 5v15M3 16h18v4M21 16v-3.5a3 3 0 0 0-3-3h-7.5V16"
   }
  ],
  [
   "circle",
   {
    "cx": "6.8",
    "cy": "12.5",
    "r": "1.9"
   }
  ]
 ],
 "cross": [
  [
   "path",
   {
    "d": "M9 3.5h6v5.5h5.5v6H15v5.5H9V15H3.5V9H9z"
   }
  ]
 ],
 "briefcase": [
  [
   "rect",
   {
    "x": "3",
    "y": "7",
    "width": "18",
    "height": "13",
    "rx": "1.5"
   }
  ],
  [
   "path",
   {
    "d": "M9 7V4.5h6V7M3 12.5h18M11 12.5v2h2v-2"
   }
  ]
 ],
 "helmet": [
  [
   "path",
   {
    "d": "M2.5 17.5h19"
   }
  ],
  [
   "path",
   {
    "d": "M5 17.5a7 7 0 0 1 14 0"
   }
  ],
  [
   "path",
   {
    "d": "M10 11V6.6a2 2 0 0 1 4 0V11"
   }
  ]
 ],
 "truck": [
  [
   "path",
   {
    "d": "M2.5 6h11v10h-11z"
   }
  ],
  [
   "path",
   {
    "d": "M13.5 9.5h4l3.5 3.5v3h-7.5"
   }
  ],
  [
   "circle",
   {
    "cx": "6.5",
    "cy": "17.5",
    "r": "1.8"
   }
  ],
  [
   "circle",
   {
    "cx": "17",
    "cy": "17.5",
    "r": "1.8"
   }
  ]
 ],
 "cloud": [
  [
   "path",
   {
    "d": "M7 18.5a4 4 0 0 1-.6-7.95 5.5 5.5 0 0 1 10.6-1.3A4.6 4.6 0 0 1 17.4 18.5z"
   }
  ]
 ],
 "building": [
  [
   "rect",
   {
    "x": "5",
    "y": "3",
    "width": "14",
    "height": "18"
   }
  ],
  [
   "path",
   {
    "d": "M8.5 7h2M13.5 7h2M8.5 11h2M13.5 11h2M8.5 15h2M13.5 15h2M10.5 21v-3h3v3"
   }
  ]
 ]
};

export const PATTERNS: Record<string, { attrs: Record<string, string>; children: El[] }> = {
 "hatch": {
  "attrs": {
   "width": "7",
   "height": "7",
   "patternUnits": "userSpaceOnUse",
   "patternTransform": "rotate(45)"
  },
  "children": [
   [
    "rect",
    {
     "width": "7",
     "height": "7",
     "class": "pp-bg"
    }
   ],
   [
    "path",
    {
     "d": "M1 0V7",
     "class": "pp-ln",
     "stroke-width": "1.5"
    }
   ]
  ]
 },
 "crosshatch": {
  "attrs": {
   "width": "7",
   "height": "7",
   "patternUnits": "userSpaceOnUse",
   "patternTransform": "rotate(45)"
  },
  "children": [
   [
    "rect",
    {
     "width": "7",
     "height": "7",
     "class": "pp-bg"
    }
   ],
   [
    "path",
    {
     "d": "M0 3.5H7M3.5 0V7",
     "class": "pp-ln",
     "stroke-width": "1"
    }
   ]
  ]
 },
 "dots-dense": {
  "attrs": {
   "width": "5",
   "height": "5",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "5",
     "height": "5",
     "class": "pp-bg"
    }
   ],
   [
    "circle",
    {
     "cx": "2.5",
     "cy": "2.5",
     "r": "1.15",
     "class": "pp-dot"
    }
   ]
  ]
 },
 "dots-sparse": {
  "attrs": {
   "width": "9",
   "height": "9",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "9",
     "height": "9",
     "class": "pp-bg"
    }
   ],
   [
    "circle",
    {
     "cx": "4.5",
     "cy": "4.5",
     "r": "1.4",
     "class": "pp-dot"
    }
   ]
  ]
 },
 "hlines": {
  "attrs": {
   "width": "6",
   "height": "5",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "6",
     "height": "5",
     "class": "pp-bg"
    }
   ],
   [
    "path",
    {
     "d": "M0 2.5H6",
     "class": "pp-ln",
     "stroke-width": "1.3"
    }
   ]
  ]
 },
 "vlines": {
  "attrs": {
   "width": "5",
   "height": "6",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "5",
     "height": "6",
     "class": "pp-bg"
    }
   ],
   [
    "path",
    {
     "d": "M2.5 0V6",
     "class": "pp-ln",
     "stroke-width": "1.3"
    }
   ]
  ]
 },
 "waves": {
  "attrs": {
   "width": "12",
   "height": "7",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "12",
     "height": "7",
     "class": "pp-bg"
    }
   ],
   [
    "path",
    {
     "d": "M0 3.5Q3 0.5 6 3.5T12 3.5",
     "class": "pp-ln",
     "stroke-width": "1.1"
    }
   ]
  ]
 },
 "plus": {
  "attrs": {
   "width": "9",
   "height": "9",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "9",
     "height": "9",
     "class": "pp-bg"
    }
   ],
   [
    "path",
    {
     "d": "M4.5 2.2V6.8M2.2 4.5H6.8",
     "class": "pp-ln",
     "stroke-width": "1.2"
    }
   ]
  ]
 },
 "checker": {
  "attrs": {
   "width": "8",
   "height": "8",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "8",
     "height": "8",
     "class": "pp-bg"
    }
   ],
   [
    "rect",
    {
     "width": "4",
     "height": "4",
     "class": "pp-dot",
     "opacity": ".5"
    }
   ],
   [
    "rect",
    {
     "x": "4",
     "y": "4",
     "width": "4",
     "height": "4",
     "class": "pp-dot",
     "opacity": ".5"
    }
   ]
  ]
 },
 "brick": {
  "attrs": {
   "width": "12",
   "height": "8",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "12",
     "height": "8",
     "class": "pp-bg"
    }
   ],
   [
    "path",
    {
     "d": "M0 .5H12M0 4.5H12M3 .5V4.5M9 4.5V8",
     "class": "pp-ln",
     "stroke-width": "1"
    }
   ]
  ]
 },
 "dashes": {
  "attrs": {
   "width": "10",
   "height": "6",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "10",
     "height": "6",
     "class": "pp-bg"
    }
   ],
   [
    "path",
    {
     "d": "M1 3H6.5",
     "class": "pp-ln",
     "stroke-width": "1.4"
    }
   ]
  ]
 },
 "grid": {
  "attrs": {
   "width": "7",
   "height": "7",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "7",
     "height": "7",
     "class": "pp-bg"
    }
   ],
   [
    "path",
    {
     "d": "M0 .5H7M.5 0V7",
     "class": "pp-ln",
     "stroke-width": "1"
    }
   ]
  ]
 },
 "none": {
  "attrs": {
   "width": "4",
   "height": "4",
   "patternUnits": "userSpaceOnUse"
  },
  "children": [
   [
    "rect",
    {
     "width": "4",
     "height": "4",
     "class": "pp-flat"
    }
   ]
  ]
 }
};

function els(list: El[]): SVGElement[] {
  return list.map(([tag, a]) => s(tag, a));
}

/** The pack's line glyph (24 × 24, the stroke in the ink colour); null for a name that is not drawn. */
export function glyph(name: string | undefined, cls = "pgd-glyph"): SVGElement | null {
  const g = name ? GLYPHS[name] : undefined;
  if (!g) return null;
  return s("svg", { class: cls, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "1.6",
    "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", focusable: "false", "data-glyph": name },
    ...els(g));
}

/** A strip filled with the pack's pattern (its own defs, so it never clashes with a chart's); null when unknown. */
export function patternStrip(name: string | undefined, cls: string, w = 240, hgt = 12): SVGElement | null {
  const p = name ? PATTERNS[name] : undefined;
  if (!p) return null;
  const id = uid(`pgd-m-${name}`);
  return s("svg", { class: cls, viewBox: `0 0 ${w} ${hgt}`, preserveAspectRatio: "none", "aria-hidden": "true",
    focusable: "false", "data-motif": name },
    s("defs", {}, s("pattern", { id, ...p.attrs }, ...els(p.children))),
    s("rect", { width: String(w), height: String(hgt), fill: `url(#${id})` }));
}
