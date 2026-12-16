/** Ten taps, each at most 600ms apart and all within five seconds. */
export function titleTapSequence(previous: number[], now: number): { taps: number[]; unlock: boolean } {
  const recent = previous.length && now - previous[previous.length - 1] <= 600
    ? previous.filter(time => now - time <= 5000) : [];
  const taps = [...recent, now];
  return taps.length >= 10 ? { taps: [], unlock: true } : { taps, unlock: false };
}
