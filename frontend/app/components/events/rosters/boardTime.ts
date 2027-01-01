const UNITS: readonly [suffix: string, seconds: number][] = [
  ['y', 365 * 86400],
  ['mo', 30 * 86400],
  ['w', 7 * 86400],
  ['d', 86400],
  ['h', 3600],
  ['m', 60],
];

/** Elapsed time since `iso` as `2d`, `3h`, `5m`; `now` under a minute. */
export function compactAgo(iso: string, now: Date = new Date()): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return iso;
  const elapsed = Math.max(0, (now.getTime() - then) / 1000);
  for (const [suffix, size] of UNITS) {
    if (elapsed >= size) return `${Math.floor(elapsed / size)}${suffix}`;
  }
  return 'now';
}
