import { useEffect, useState } from 'react';

// The server's clock, projected onto the monotonic local one. Of the recent snapshots, the one
// with the shortest round trip gives the best estimate (its error is at most half that trip).
const SAMPLE_TTL_MS = 60_000;
let best: { offset: number; roundTrip: number; at: number } | null = null;
let resetAt = 0;

export const serverClock = {
  sample(serverNow: number, sentAt: number, receivedAt: number) {
    // Sent before the phone slept: the local clock may have paused, faking a short round trip.
    if (sentAt < resetAt) return;
    const roundTrip = receivedAt - sentAt;
    if (!best || roundTrip <= best.roundTrip || receivedAt - best.at > SAMPLE_TTL_MS) {
      best = { offset: serverNow - (sentAt + receivedAt) / 2, roundTrip, at: receivedAt };
    }
  },
  /** Forget the estimate: `performance.now()` may have stood still while the phone slept. */
  reset() {
    best = null;
    resetAt = performance.now();
  },
  /** Milliseconds left until a server moment, never negative. */
  until(moment: number): number {
    if (!best) return Infinity;
    return Math.max(0, moment - (performance.now() + best.offset));
  },
};

/** Milliseconds until `moment`, refreshed ten times a second. */
export function useRemaining(moment: number): number {
  const [remaining, setRemaining] = useState(() => serverClock.until(moment));
  useEffect(() => {
    const tick = () => setRemaining(serverClock.until(moment));
    tick();
    const timer = window.setInterval(tick, 100);
    return () => window.clearInterval(timer);
  }, [moment]);
  return remaining;
}
