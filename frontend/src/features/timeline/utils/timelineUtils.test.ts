import { describe, expect, it } from 'vitest';
import { dragTime, maxZoom, rulerStep } from './timelineUtils';
import { formatTimeDisplay } from '../../../shared/lib/format';

describe('maxZoom', () => {
  it('reaches the same frame width for any video length', () => {
    for (const frames of [3000, 180_000]) expect((maxZoom(frames, 900) * 900) / frames).toBeCloseTo(24);
  });

  it('never goes below the whole video and stays within the layout limit', () => {
    expect(maxZoom(10, 900)).toBe(1);
    expect(maxZoom(5_000_000, 1000) * 1000).toBe(16_000_000);
  });
});

describe('dragTime', () => {
  it('lands on a frame boundary', () => {
    expect(dragTime(1.013, 25, 600, [])).toBe(1);
    expect(dragTime(1.03, 25, 600, [])).toBe(1.04);
  });

  it('prefers a close target over the frame grid', () => {
    expect(dragTime(1.03, 25, 50, [1.05, 1.1])).toBe(1.05);
  });

  it('snaps no farther than 8 px, so neighbouring frames stay reachable', () => {
    expect(dragTime(1.04, 25, 600, [1])).toBe(1.04);
    expect(dragTime(1.12, 25, 10, [1])).toBe(1);
  });
});

describe('rulerStep with fps', () => {
  it('shows single frames only when they are wide enough', () => {
    expect(rulerStep(600, 72, 25)).toEqual({ major: 0.2, minor: 0.04 });
    expect(rulerStep(100, 72, 25)).toEqual({ major: 1, minor: 0.5 });
  });
});

describe('formatTimeDisplay', () => {
  it('does not lose a hundredth to rounding', () => {
    expect(formatTimeDisplay(6.52)).toBe('00:06.52');
    expect(formatTimeDisplay(59.999)).toBe('00:59.99');
    expect(formatTimeDisplay(3725.04)).toBe('1:02:05.04');
  });
});
