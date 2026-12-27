import type { Call, Service } from "../types";

export type Point = readonly [x: number, z: number];

/** Where each part stands on the table. Customers come in on the left, records sit on the right. */
export type Places = Record<string, Point>;
export const PLACES: Places = {
  storefront: [-9.8, 0.4], gateway: [-6, 0.4],
  recommend: [-1.8, -9], catalog: [-1.8, -5.6], search: [-1.8, -2.2], cart: [-1.8, 1.2], checkout: [-1.8, 4.6],
  email: [-1.8, 8], "products-db": [2.9, -3.9], "cart-memory": [2.9, -0.4],
  payments: [2.9, 3], stock: [2.9, 6.4], delivery: [2.9, 9.8], bank: [7.2, 3], "orders-db": [7.2, 6.4],
};

const ROW = 3.5, COLUMN = 5.8, TALLEST = 7;

/**
 * Draws a map for any company from its own list of parts and links.
 *
 * Parts are placed in columns by how far they are from the customer. Within a column, each part sits
 * near the parts that use it, which keeps the paths short.
 */
export function arrange(services: Service[], calls: Call[]): Places {
  const ids = services.map((s) => s.id);
  const users = new Map(ids.map((id) => [id, calls.filter((c) => c.callee === id && c.caller !== id).map((c) => c.caller)]));
  const depth = new Map<string, number>();
  const measure = (id: string, seen: Set<string>): number => {
    const known = depth.get(id);
    if (known !== undefined) return known;
    if (seen.has(id)) return 0; // two parts that call each other
    seen.add(id);
    const above = (users.get(id) ?? []).map((u) => measure(u, seen) + 1);
    seen.delete(id);
    const value = Math.max(0, ...above);
    if (seen.size === 0) depth.set(id, value);
    return value;
  };
  for (const id of ids) depth.set(id, measure(id, new Set()));

  const columns: string[][] = [];
  for (const id of ids) (columns[depth.get(id)!] ??= []).push(id);
  const places: Places = {};
  let x = 0;
  for (const column of columns.filter(Boolean)) {
    const wish = (id: string) => {
      const rows = (users.get(id) ?? []).flatMap((u) => (places[u] ? [places[u]![1]] : []));
      return rows.length ? rows.reduce((a, b) => a + b, 0) / rows.length : 0;
    };
    const sorted = column.map((id, i) => ({ id, at: wish(id), i })).sort((a, b) => a.at - b.at || a.i - b.i);
    const strips = Math.ceil(sorted.length / TALLEST), tall = Math.ceil(sorted.length / strips);
    for (let strip = 0; strip < strips; strip++) {
      const part = sorted.slice(strip * tall, (strip + 1) * tall);
      // Whole rows only, so there is always a free lane between rows for paths passing by.
      const middle = part.reduce((sum, p) => sum + p.at, 0) / part.length / ROW;
      const first = Math.round(middle - (part.length - 1) / 2);
      part.forEach((p, i) => { places[p.id] = [x, (first + i) * ROW]; });
      x += COLUMN;
    }
  }
  const xs = Object.values(places).map((p) => p[0]), zs = Object.values(places).map((p) => p[1]);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cz = (Math.min(...zs) + Math.max(...zs)) / 2;
  return Object.fromEntries(Object.entries(places).map(([id, [px, pz]]) => [id, [px - cx, pz - cz] as const]));
}

/** Paths turn at right angles, like streets, and use the lanes between rows to pass other parts. */
export function route({ caller, callee }: Pick<Call, "caller" | "callee">, places: Places = PLACES): Point[] {
  const a = places[caller], b = places[callee];
  if (!a || !b) return [];
  const between = (from: number, to: number, line: number, axis: 0 | 1) =>
    Object.values(places).some((p) => p[axis === 0 ? 1 : 0] === line && p[axis] > Math.min(from, to) + 0.1 && p[axis] < Math.max(from, to) - 0.1);
  if (a[1] === b[1] && !between(a[0], b[0], a[1], 0)) return [a, b];
  if (a[0] === b[0]) {
    if (!between(a[1], b[1], a[0], 1)) return [a, b];
    const side = a[0] - COLUMN / 2;
    return [a, [side, a[1]], [side, b[1]], b];
  }
  if (Math.abs(b[0] - a[0]) <= COLUMN + 0.5) {
    const middle = (a[0] + b[0]) / 2;
    return [a, [middle, a[1]], [middle, b[1]], b];
  }
  const step = Math.sign(b[0] - a[0]) * (COLUMN / 2);
  const lane = b[1] + (a[1] < b[1] ? -ROW / 2 : ROW / 2);
  return [a, [a[0] + step, a[1]], [a[0] + step, lane], [b[0] - step, lane], [b[0] - step, b[1]], b];
}

/** The point a given share (0 to 1) of the way along a path. */
export function along(path: Point[], share: number): Point {
  const lengths = path.slice(1).map((p, i) => Math.hypot(p[0] - path[i]![0], p[1] - path[i]![1]));
  let left = lengths.reduce((sum, l) => sum + l, 0) * share;
  for (const [i, length] of lengths.entries()) {
    const from = path[i]!, to = path[i + 1]!;
    if (left <= length || i === lengths.length - 1) {
      const t = length ? Math.min(left / length, 1) : 0;
      return [from[0] + (to[0] - from[0]) * t, from[1] + (to[1] - from[1]) * t];
    }
    left -= length;
  }
  return path[0] ?? [0, 0];
}
