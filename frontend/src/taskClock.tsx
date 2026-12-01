// The soft clock on a study-plan task. It shows while the flashcards or the Blitz
// opened from that task are on screen, counts only time the student is actually
// there, and never closes anything: when it runs out, the plan offers to save the
// unfinished terms for next time (plan.tsx), and the student decides.

import { useEffect, useRef, useState } from "react";
import type { PlanTask, PlanTaskResult } from "./progress";

// One sitting on one task. Mutated in place so closing the study screen can read
// the totals without re-rendering the app every second.
export type Sitting = { task: PlanTask; seconds: number; results: PlanTaskResult[] };

// No pointer or key activity for this long pauses the clock, so an unattended
// screen can't run a task out. Longer than a Blitz term, so thinking or speaking
// through one answer doesn't pause it.
const IDLE_MS = 90_000;

function mmss(s: number): string {
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function TaskClock({ sitting }: { sitting: Sitting }) {
  const [seconds, setSeconds] = useState(sitting.seconds);
  const [paused, setPaused] = useState(false);
  const lastInput = useRef(Date.now());

  useEffect(() => {
    lastInput.current = Date.now();
    const touch = () => { lastInput.current = Date.now(); };
    const events = ["pointermove", "pointerdown", "keydown", "wheel", "touchstart"];
    events.forEach((e) => window.addEventListener(e, touch, { passive: true, capture: true }));
    const id = window.setInterval(() => {
      const away = document.visibilityState !== "visible" || Date.now() - lastInput.current > IDLE_MS;
      setPaused(away);
      if (away) return;
      sitting.seconds += 1;
      setSeconds(sitting.seconds);
    }, 1000);
    return () => {
      window.clearInterval(id);
      events.forEach((e) => window.removeEventListener(e, touch, { capture: true }));
    };
  }, [sitting]);

  const left = sitting.task.minutes * 60 - ((sitting.task.spent_seconds ?? 0) + seconds);
  const up = left <= 0;

  return (
    <div className="pointer-events-none fixed inset-x-0 top-2 z-[60] flex justify-center px-4">
      <div className="rounded-full border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-700 shadow-lg dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">
        {up ? (
          <span role="status">Time's up. Keep going, or close this to save the rest for later.</span>
        ) : (
          <span>
            <span className="font-mono tabular-nums">{mmss(left)}</span> left on this task
            {paused && " (paused)"}
          </span>
        )}
      </div>
    </div>
  );
}
