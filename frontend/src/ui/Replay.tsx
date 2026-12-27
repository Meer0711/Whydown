import { useEffect, useState } from "react";
import { type Actions, useStore } from "../store";
import type { Health, Timeline } from "../types";

const LETTERS: Record<string, Health> = { o: "ok", s: "slow", t: "strained", f: "failing", n: "no_data" };
const FRAME = 130, SPEEDS = [1, 2, 4];

export const healthAt = (timeline: Timeline, index: number): Record<string, Health> =>
  Object.fromEntries(Object.entries(timeline.health).map(([id, line]) => [id, LETTERS[line[index] ?? "n"] ?? "no_data"]));

/** Moves the map back in time, so people can see where the trouble began and how it spread. */
export function Replay({ actions, still }: { actions: Actions; still: boolean }) {
  const { insight, moment, company, shop } = useStore();
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const timeline = insight!.timeline, last = timeline.minutes.length - 1, at = moment ?? last;
  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => {
      if (at + 1 >= last) { setPlaying(false); actions.replay(null); } else actions.replay(at + 1);
    }, (still ? FRAME * 4 : FRAME) / speed);
    return () => clearTimeout(timer);
  }, [playing, at, last, actions, still, speed]);

  const minute = timeline.minutes[at] ?? 0, end = timeline.minutes[last] || 1;
  const names = new Map((company ?? shop)?.services.map((s) => [s.id, s.name]));
  const event = timeline.events.findLast((e) => e.minute <= minute);
  const bad = Object.values(healthAt(timeline, at)).filter((h) => h === "failing" || h === "slow").length;
  const state = bad === 0 ? "Everything measures normal" : `${bad} ${bad === 1 ? "part" : "parts"} in trouble`;
  return (
    <div className="replay" role="region" aria-label="Replay">
      <button
        id="play" onClick={() => { if (playing) setPlaying(false); else { if (moment === null) actions.replay(0); setPlaying(true); } }}
      >{playing ? "Pause" : "Replay"}</button>
      <button id="speed" className="small" aria-label={`Speed ${speed} times. Change it`} onClick={() => setSpeed(SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length]!)}>{speed}×</button>
      <div className="track">
        <input
          id="moment" type="range" min={0} max={last} value={at} aria-label="Moment" aria-valuetext={`Minute ${Math.round(minute)}. ${state}`}
          onChange={(e) => { const next = Number(e.target.value); setPlaying(false); actions.replay(next === last ? null : next); }}
        />
        {timeline.events.filter((e) => e.minute >= 0 && e.minute <= end).map((e, i) => <i key={i} style={{ left: `${(e.minute / end) * 100}%` }} title={e.text} />)}
        {insight!.impact.ended_minute !== null && <i className="recovered" style={{ left: `${(insight!.impact.ended_minute / end) * 100}%` }} title="Recovered" />}
        <p>
          <strong>{moment === null ? "Now" : `Minute ${Math.round(minute)}`}</strong> {state}
          {event && moment !== null && <span className="event">{names.get(event.service)}: {event.text}</span>}
        </p>
      </div>
    </div>
  );
}
