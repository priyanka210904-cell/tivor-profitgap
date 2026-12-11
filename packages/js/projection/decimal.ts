// Exact decimal numbers on BigInt for the projection evaluator (10-TIVOR-SOLUTIONS §5.3; CLAUDE.md N3).
// A value is coefficient x 10^exponent with a BigInt coefficient: never a binary float.
// Every operation is correctly rounded to 34 significant digits with ROUND_HALF_EVEN, exactly as the server's
// decimal.Context(prec=34, rounding=ROUND_HALF_EVEN) (packages/py/pg/prescribe/projection_formulas.py).
// roundHalfUp(places) is the exact quantise used by round() and by display rounding.

export const PRECISION = 34;
const DECIMAL_STRING = /^-?[0-9]+(\.[0-9]+)?$/;

function pow10(n: number): bigint {
  return 10n ** BigInt(n);
}

function abs(x: bigint): bigint {
  return x < 0n ? -x : x;
}

function digitCount(x: bigint): number {
  return abs(x).toString().length;
}

export class Dec {
  readonly c: bigint;
  readonly e: number;

  constructor(c: bigint, e: number) {
    if (c === 0n) {
      this.c = 0n;
      this.e = 0;
      return;
    }
    let cc = c;
    let ee = e;
    while (cc % 10n === 0n) {
      cc /= 10n;
      ee += 1;
    }
    this.c = cc;
    this.e = ee;
  }

  static parse(text: string): Dec {
    if (typeof text !== "string" || !DECIMAL_STRING.test(text)) {
      throw new TypeError(`not a plain decimal string: ${String(text)}`);
    }
    const neg = text.startsWith("-");
    const body = neg ? text.slice(1) : text;
    const point = body.indexOf(".");
    const digits = point < 0 ? body : body.slice(0, point) + body.slice(point + 1);
    const c = BigInt(digits);
    return new Dec(neg ? -c : c, point < 0 ? 0 : -(body.length - point - 1));
  }

  static int(n: number): Dec {
    return new Dec(BigInt(n), 0);
  }

  isZero(): boolean {
    return this.c === 0n;
  }

  isNegative(): boolean {
    return this.c < 0n;
  }

  cmp(o: Dec): number {
    const e = Math.min(this.e, o.e);
    const a = this.c * pow10(this.e - e);
    const b = o.c * pow10(o.e - e);
    return a < b ? -1 : a > b ? 1 : 0;
  }

  // Exact (unrounded) sum: used only for range checks, never in formula arithmetic.
  exactAdd(o: Dec): Dec {
    const e = Math.min(this.e, o.e);
    return new Dec(this.c * pow10(this.e - e) + o.c * pow10(o.e - e), e);
  }

  add(o: Dec): Dec {
    const e = Math.min(this.e, o.e);
    return round34(this.c * pow10(this.e - e) + o.c * pow10(o.e - e), e);
  }

  sub(o: Dec): Dec {
    return this.add(new Dec(-o.c, o.e));
  }

  mul(o: Dec): Dec {
    return round34(this.c * o.c, this.e + o.e);
  }

  neg(): Dec {
    return round34(-this.c, this.e);
  }

  plus(): Dec {
    return round34(this.c, this.e);
  }

  // Correctly rounded quotient (34 significant digits, half even). The caller refuses a zero divisor.
  div(o: Dec): Dec {
    if (o.c === 0n) throw new RangeError("division by zero");
    if (this.c === 0n) return ZERO;
    const neg = this.c < 0n !== o.c < 0n;
    const a = abs(this.c);
    const b = abs(o.c);
    const k = Math.max(0, PRECISION + 2 + digitCount(b) - digitCount(a));
    const num = a * pow10(k);
    const q = num / b;
    const r = num % b;
    const drop = digitCount(q) - PRECISION;
    let kept = q;
    let exp = this.e - o.e - k;
    if (drop > 0) {
      const unit = pow10(drop);
      kept = q / unit;
      const rest = q % unit;
      const half = 5n * pow10(drop - 1);
      if (rest > half || (rest === half && (r !== 0n || (kept & 1n) === 1n))) kept += 1n;
      exp += drop;
    }
    return new Dec(neg ? -kept : kept, exp);
  }

  // Quantise to `places` decimals, ties away from zero (ROUND_HALF_UP). Exact.
  roundHalfUp(places: number): Dec {
    if (this.e >= -places) return this;
    const drop = -places - this.e;
    const unit = pow10(drop);
    const a = abs(this.c);
    let q = a / unit;
    if (2n * (a % unit) >= unit) q += 1n;
    return new Dec(this.c < 0n ? -q : q, -places);
  }

  // True when (this - base) is a whole multiple of step (exact).
  onStep(base: Dec, step: Dec): boolean {
    const diff = this.exactAdd(new Dec(-base.c, base.e));
    const e = Math.min(diff.e, step.e);
    const a = diff.c * pow10(diff.e - e);
    const b = step.c * pow10(step.e - e);
    return b !== 0n && a % b === 0n;
  }

  // Digits of |value| with exactly `places` decimals; the value must already be quantised to `places`.
  absFixed(places: number): string {
    const scaled = abs(this.c) * pow10(this.e + places);
    let s = scaled.toString();
    if (places === 0) return s;
    while (s.length <= places) s = "0" + s;
    return s.slice(0, s.length - places) + "." + s.slice(s.length - places);
  }
}

export const ZERO = new Dec(0n, 0);

function round34(c: bigint, e: number): Dec {
  const d = digitCount(c);
  if (d <= PRECISION) return new Dec(c, e);
  const drop = d - PRECISION;
  const unit = pow10(drop);
  const a = abs(c);
  let q = a / unit;
  const twice = 2n * (a % unit);
  if (twice > unit || (twice === unit && (q & 1n) === 1n)) q += 1n;
  return new Dec(c < 0n ? -q : q, e + drop);
}

// Plain notation, no exponent, no trailing zeros, "0" for zero, ASCII minus. Same rule as the server's canon().
export function canon(v: Dec): string {
  if (v.c === 0n) return "0";
  const s = abs(v.c).toString();
  let out: string;
  if (v.e >= 0) out = s + "0".repeat(v.e);
  else {
    const point = s.length + v.e;
    out = point > 0 ? s.slice(0, point) + "." + s.slice(point) : "0." + "0".repeat(-point) + s;
  }
  return (v.c < 0n ? "-" : "") + out;
}
