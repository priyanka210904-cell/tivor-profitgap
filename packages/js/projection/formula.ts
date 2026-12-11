// The one safe formula language of projections, browser twin (10-TIVOR-SOLUTIONS §5.3; registry/projections.yaml
// `grammar`). Step for step the same as the server twin packages/py/pg/prescribe/projection_formulas.py:
// tokenise -> recursive-descent parse into a plain tree -> walk the tree with exact decimals (decimal.ts).
// No eval, no dynamic code, no `with`. Names resolve only from four null-prototype maps with own-key checks.
//
//   expr    := term (('+' | '-') term)*
//   term    := unary (('*' | '/') unary)*
//   unary   := '-' unary | primary
//   primary := literal | name | func '(' expr (',' expr)* ')' | '(' expr ')'
//   name    := ('b' | 'l' | 'o' | 'build') '.' [a-z][a-z0-9_]*     build.* only cost_low, cost_high, running_monthly
//   func    := min (2-8 args) | max (2-8 args) | round (1-2 args; the second a literal 0..6)
//   literal := 0 | 1 | 2 | 12 | 100 | 365
// At most 600 characters; nesting (brackets, calls, unary minus) at most 32. − × ÷ are read as - * /.

import { Dec } from "./decimal.ts";

export const MAX_LENGTH = 600;
export const MAX_DEPTH = 32;
const LITERALS = new Set(["0", "1", "2", "12", "100", "365"]);
const NAMESPACES = new Set(["b", "l", "o", "build"]);
const BUILD_FIELDS = new Set(["cost_low", "cost_high", "running_monthly"]);
const FUNCTIONS: Record<string, [number, number]> = { min: [2, 8], max: [2, 8], round: [1, 2] };
const FIELD = /^[a-z][a-z0-9_]*$/;
const TYPOGRAPHIC: Record<string, string> = { "−": "-", "×": "*", "÷": "/" };

export class ProjectionError extends Error {
  code: string;

  constructor(code: string, message: string) {
    super(`${code}: ${message}`);
    this.code = code;
  }
}

export type Node =
  | { k: "num"; text: string }
  | { k: "name"; ns: string; field: string }
  | { k: "neg"; x: Node }
  | { k: "bin"; op: string; a: Node; b: Node }
  | { k: "call"; fn: string; args: Node[] }
  | { k: "round"; x: Node; digits: number };

type Tok = { kind: "op" | "num" | "name" | "func"; text: string };

export type Scope = { b: Record<string, Dec>; l: Record<string, Dec>; o: Record<string, Dec>; build: Record<string, Dec> };

function isWordChar(ch: string): boolean {
  return /^[A-Za-z0-9_]$/.test(ch);
}

function tokens(src: string): Tok[] {
  const toks: Tok[] = [];
  let i = 0;
  const n = src.length;
  while (i < n) {
    const ch = src[i];
    if (ch === " " || ch === "\t") {
      i += 1;
    } else if ("+-*/(),".includes(ch)) {
      toks.push({ kind: "op", text: ch });
      i += 1;
    } else if (ch >= "0" && ch <= "9") {
      let j = i;
      while (j < n && (isWordChar(src[j]) || src[j] === ".")) j += 1;
      const text = src.slice(i, j);
      if (!LITERALS.has(text)) throw new ProjectionError("PARSE_ERROR", `number ${JSON.stringify(text)} is not an allowed literal`);
      toks.push({ kind: "num", text });
      i = j;
    } else if (/^[A-Za-z_]$/.test(ch)) {
      let j = i;
      while (j < n && isWordChar(src[j])) j += 1;
      const word = src.slice(i, j);
      if (j < n && src[j] === ".") {
        let k = j + 1;
        while (k < n && isWordChar(src[k])) k += 1;
        const field = src.slice(j + 1, k);
        if (!NAMESPACES.has(word) || !FIELD.test(field)) {
          throw new ProjectionError("PARSE_ERROR", `${JSON.stringify(src.slice(i, k))} is not a registered name`);
        }
        if (word === "build" && !BUILD_FIELDS.has(field)) throw new ProjectionError("PARSE_ERROR", `build.${field} is not a build field`);
        toks.push({ kind: "name", text: `${word}.${field}` });
        i = k;
      } else {
        if (!Object.hasOwn(FUNCTIONS, word)) throw new ProjectionError("PARSE_ERROR", `${JSON.stringify(word)} is not allowed`);
        toks.push({ kind: "func", text: word });
        i = j;
      }
    } else {
      throw new ProjectionError("PARSE_ERROR", `character ${JSON.stringify(ch)} is not allowed`);
    }
  }
  return toks;
}

class Parser {
  toks: Tok[];
  pos: number;
  depth: number;

  constructor(toks: Tok[]) {
    this.toks = toks;
    this.pos = 0;
    this.depth = 0;
  }

  peek(): Tok | null {
    return this.pos < this.toks.length ? this.toks[this.pos] : null;
  }

  isOp(text: string): boolean {
    const t = this.peek();
    return t !== null && t.kind === "op" && t.text === text;
  }

  takeOp(text: string): void {
    if (!this.isOp(text)) {
      const t = this.peek();
      throw new ProjectionError("PARSE_ERROR", `expected '${text}', found ${t ? `'${t.text}'` : "end"}`);
    }
    this.pos += 1;
  }

  enter(): void {
    this.depth += 1;
    if (this.depth > MAX_DEPTH) throw new ProjectionError("PARSE_ERROR", `nesting deeper than ${MAX_DEPTH}`);
  }

  expr(): Node {
    let node = this.term();
    while (this.isOp("+") || this.isOp("-")) {
      const op = this.toks[this.pos].text;
      this.pos += 1;
      node = { k: "bin", op, a: node, b: this.term() };
    }
    return node;
  }

  term(): Node {
    let node = this.unary();
    while (this.isOp("*") || this.isOp("/")) {
      const op = this.toks[this.pos].text;
      this.pos += 1;
      node = { k: "bin", op, a: node, b: this.unary() };
    }
    return node;
  }

  unary(): Node {
    if (this.isOp("-")) {
      this.pos += 1;
      this.enter();
      const node: Node = { k: "neg", x: this.unary() };
      this.depth -= 1;
      return node;
    }
    return this.primary();
  }

  primary(): Node {
    const tok = this.peek();
    if (tok === null) throw new ProjectionError("PARSE_ERROR", "unexpected end of formula");
    if (tok.kind === "num") {
      this.pos += 1;
      return { k: "num", text: tok.text };
    }
    if (tok.kind === "name") {
      this.pos += 1;
      const dot = tok.text.indexOf(".");
      return { k: "name", ns: tok.text.slice(0, dot), field: tok.text.slice(dot + 1) };
    }
    if (tok.kind === "func") {
      this.pos += 1;
      this.takeOp("(");
      this.enter();
      const args = [this.expr()];
      while (this.isOp(",")) {
        this.pos += 1;
        args.push(this.expr());
      }
      this.takeOp(")");
      this.depth -= 1;
      const [lo, hi] = FUNCTIONS[tok.text];
      if (args.length < lo || args.length > hi) {
        throw new ProjectionError("PARSE_ERROR", `${tok.text} takes ${lo} to ${hi} arguments, got ${args.length}`);
      }
      if (tok.text === "round") {
        let digits = 0;
        if (args.length === 2) {
          const d = args[1];
          if (d.k !== "num" || !["0", "1", "2"].includes(d.text)) {
            throw new ProjectionError("PARSE_ERROR", "round digits must be a literal from 0 to 6");
          }
          digits = parseInt(d.text, 10);
        }
        return { k: "round", x: args[0], digits };
      }
      return { k: "call", fn: tok.text, args };
    }
    if (this.isOp("(")) {
      this.pos += 1;
      this.enter();
      const node = this.expr();
      this.takeOp(")");
      this.depth -= 1;
      return node;
    }
    throw new ProjectionError("PARSE_ERROR", `unexpected '${tok.text}'`);
  }
}

const CACHE = new Map<string, Node>();

export function parse(formula: string): Node {
  if (typeof formula !== "string") throw new ProjectionError("PARSE_ERROR", "a formula is a string");
  const hit = CACHE.get(formula);
  if (hit !== undefined) return hit;
  if (formula.length > MAX_LENGTH) throw new ProjectionError("PARSE_ERROR", `longer than ${MAX_LENGTH} characters`);
  let src = "";
  for (const ch of formula) src += Object.hasOwn(TYPOGRAPHIC, ch) ? TYPOGRAPHIC[ch] : ch;
  const p = new Parser(tokens(src));
  if (p.peek() === null) throw new ProjectionError("PARSE_ERROR", "empty formula");
  const node = p.expr();
  const rest = p.peek();
  if (rest !== null) throw new ProjectionError("PARSE_ERROR", `unexpected '${rest.text}'`);
  CACHE.set(formula, node);
  return node;
}

// Every "ns.field" a parsed formula reads.
export function names(node: Node, out: Set<string> = new Set()): Set<string> {
  switch (node.k) {
    case "name":
      out.add(`${node.ns}.${node.field}`);
      break;
    case "neg":
    case "round":
      names(node.x, out);
      break;
    case "bin":
      names(node.a, out);
      names(node.b, out);
      break;
    case "call":
      for (const a of node.args) names(a, out);
      break;
    default:
      break;
  }
  return out;
}

export function evaluate(node: Node, scope: Scope): Dec {
  switch (node.k) {
    case "num":
      return Dec.parse(node.text);
    case "name": {
      const table = scope[node.ns as keyof Scope];
      if (table === undefined || !Object.hasOwn(table, node.field) || !(table[node.field] instanceof Dec)) {
        throw new ProjectionError("UNKNOWN_NAME", `${node.ns}.${node.field} is not in the scope`);
      }
      return table[node.field];
    }
    case "neg":
      return evaluate(node.x, scope).neg();
    case "bin": {
      const a = evaluate(node.a, scope);
      const b = evaluate(node.b, scope);
      if (node.op === "+") return a.add(b);
      if (node.op === "-") return a.sub(b);
      if (node.op === "*") return a.mul(b);
      if (b.isZero()) throw new ProjectionError("DIVISION_BY_ZERO", "division by zero");
      return a.div(b);
    }
    case "call": {
      const values = node.args.map((a) => evaluate(a, scope));
      let pick = values[0];
      for (const v of values.slice(1)) {
        if ((node.fn === "min" && v.cmp(pick) < 0) || (node.fn === "max" && v.cmp(pick) > 0)) pick = v;
      }
      return pick.plus();
    }
    case "round":
      return evaluate(node.x, scope).roundHalfUp(node.digits);
    default:
      throw new ProjectionError("PARSE_ERROR", "unknown node");
  }
}

export function run(formula: string, scope: Scope): Dec {
  return evaluate(parse(formula), scope);
}

export function emptyScope(): Scope {
  return { b: Object.create(null), l: Object.create(null), o: Object.create(null), build: Object.create(null) };
}
