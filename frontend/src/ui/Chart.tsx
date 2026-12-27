import { type KeyboardEvent, type PointerEvent, useEffect, useRef, useState } from "react";

export const show = (v: number) => (v >= 1000 ? Math.round(v).toLocaleString() : v >= 100 ? v.toFixed(0) : v >= 10 ? v.toFixed(1) : v.toFixed(2)).replace(/\.0+$/, "");

/** The next round number above, so the scale reads easily. */
const round = (v: number) => {
  const ten = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 4, 5, 10].map((n) => n * ten).find((n) => n >= v) ?? v;
};

export interface Mark { minute: number; text: string }

/** One line over time. A gap in the data is a gap in the line. Point, or use the arrow keys, to read a value. */
export function LineChart({ minutes, values, unit, label, normal = null, marks = [], height = 180, axis = true, names }: {
  minutes: number[]; values: (number | null)[]; unit: string; label: string; normal?: number | null; marks?: Mark[]; height?: number; axis?: boolean;
  /** Words for the time axis, for charts over days instead of minutes. */
  names?: { tick: (minute: number) => string; at: (index: number) => string };
}) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(480);
  const [at, setAt] = useState<number | null>(null);
  const empty = values.every((v) => v === null);
  useEffect(() => {
    const watch = new ResizeObserver(([e]) => { if (e) setWidth(Math.max(e.contentRect.width, 80)); });
    if (box.current) watch.observe(box.current);
    return () => watch.disconnect();
  }, [empty]);
  const known = values.filter((v): v is number => v !== null);
  if (known.length === 0) return <div ref={box} style={{ width: "100%" }}><p className="quiet">No readings.</p></div>;
  const left = axis ? 40 : 2, right = 8, top = 10, bottom = axis ? 24 : 4;
  const highest = Math.max(...known, normal ?? 0, unit === "%" ? 1 : 0) || 1;
  const most = axis ? (unit === "%" ? Math.min(round(highest), 100) : round(highest)) : highest * 1.08, last = minutes.at(-1) || 1;
  const x = (m: number) => left + (m / last) * (width - left - right), y = (v: number) => top + (1 - v / most) * (height - top - bottom);
  let path = "", open = false;
  // One reading between two gaps makes no line, so it is drawn as a dot.
  const alone = values.flatMap((v, i) => (v !== null && (values[i - 1] ?? null) === null && (values[i + 1] ?? null) === null ? [i] : []));
  values.forEach((v, i) => {
    if (v === null) { open = false; return; }
    path += `${open ? "L" : "M"}${x(minutes[i]!).toFixed(1)} ${y(v).toFixed(1)}`;
    open = true;
  });
  const point = (e: PointerEvent) => {
    const m = ((e.clientX - box.current!.getBoundingClientRect().left - left) / (width - left - right)) * last;
    setAt(minutes.reduce((best, v, i) => (Math.abs(v - m) < Math.abs(minutes[best]! - m) ? i : best), 0));
  };
  const keys = (e: KeyboardEvent) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (by) { e.preventDefault(); setAt(Math.max(0, Math.min(minutes.length - 1, (at ?? minutes.length - 1) + by))); }
  };
  const words = (i: number) => `${names ? names.at(i) : `Minute ${Math.round(minutes[i]!)}`}: ${values[i] === null ? "no reading" : `${show(values[i]!)} ${unit}`}`;
  const now = known.at(-1)!;
  return (
    <div
      ref={box} className="chart" role="slider" tabIndex={0} aria-label={`${label}. ${names ? "Latest" : "Now"} ${show(now)} ${unit}, highest ${show(Math.max(...known))}${normal === null ? "" : `, normally ${show(normal)}`}`}
      aria-valuemin={0} aria-valuemax={minutes.length - 1} aria-valuenow={at ?? minutes.length - 1} aria-valuetext={words(at ?? minutes.length - 1)}
      onPointerMove={point} onPointerDown={point} onPointerLeave={() => setAt(null)} onBlur={() => setAt(null)} onKeyDown={keys}
    >
      <svg width={width} height={height} aria-hidden>
        {axis && [0, 0.5, 1].map((s) => {
          const v = most * s;
          return <g key={s}><line className="grid" x1={left} x2={width - right} y1={y(v)} y2={y(v)} /><text x={left - 6} y={y(v) + 4} textAnchor="end">{show(v)}{unit === "%" && "%"}</text></g>;
        })}
        {axis && (names && width > 620 ? [0, 0.25, 0.5, 0.75, 1] : [0, 0.5, 1]).map((s) => <text key={s} x={x(last * s)} y={height - 6} textAnchor={s === 0 ? "start" : s === 1 ? "end" : "middle"}>{names ? names.tick(last * s) : s === 0 ? "Start" : `${Math.round(last * s)} min`}</text>)}
        {normal !== null && <line className="normal" x1={left} x2={width - right} y1={y(normal)} y2={y(normal)} />}
        {marks.filter((m) => m.minute >= 0 && m.minute <= last).map((m, i) => <line key={i} className="mark" x1={x(m.minute)} x2={x(m.minute)} y1={top} y2={height - bottom}><title>{m.text}</title></line>)}
        <path d={path} className="line" />
        {alone.map((i) => <circle key={i} cx={x(minutes[i]!)} cy={y(values[i]!)} r={4} />)}
        {at !== null && <line className="cross" x1={x(minutes[at]!)} x2={x(minutes[at]!)} y1={top} y2={height - bottom} />}
        {at !== null && values[at] !== null && <circle cx={x(minutes[at]!)} cy={y(values[at]!)} r={4.5} />}
      </svg>
      {at !== null && <span className="tip" style={{ left: Math.max(70, Math.min(width - 70, x(minutes[at]!))) }}>{words(at)}</span>}
    </div>
  );
}
