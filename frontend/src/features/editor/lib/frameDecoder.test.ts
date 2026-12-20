import { describe, expect, it } from 'vitest';
import { frameTimestamp } from './frameDecoder';

/** Index of the last frame that starts by `time`, which is what the decoder returns. */
const shownAt = (starts: number[], time: number) => starts.filter((s) => s <= time).length - 1;

describe('frameTimestamp', () => {
  it('finds every frame despite millisecond timestamps and a late start', () => {
    const fps = 30000 / 1001;
    const starts = Array.from({ length: 5000 }, (_, i) => Math.round((0.033 + i / fps) * 1000) / 1000);
    starts.forEach((_, i) => expect(shownAt(starts, frameTimestamp(i, fps, starts[0]))).toBe(i));
  });
});
