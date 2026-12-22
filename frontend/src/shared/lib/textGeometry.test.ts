import { describe, it, expect } from 'vitest';
import { estimateTextWidth, calculateTextRect, effectRect, settingsFromRect } from './textGeometry';

describe('estimateTextWidth', () => {
  it('returns 0 for empty text', () => {
    expect(estimateTextWidth('', 30, 1.0)).toBe(0);
  });

  it('matches backend-style width for ASCII sample', () => {
    const width = estimateTextWidth('Hello world', 30, 1.0);
    expect(width).toBeGreaterThan(100);
    expect(width).toBeLessThan(250);
  });

  it('scales with font size and multiplier', () => {
    const base = estimateTextWidth('Test', 20, 1.0);
    const scaled = estimateTextWidth('Test', 40, 1.0);
    expect(scaled).toBeGreaterThan(base);
  });
});

describe('calculateTextRect', () => {
  const settings = {
    y: 900,
    font_size: 30,
    width_multiplier: 1.0,
    height_multiplier: 1.2,
  };

  it('returns zero rect for empty text', () => {
    expect(calculateTextRect('', 1920, 1080, settings)).toEqual({ x: 0, y: 0, w: 0, h: 0 });
  });

  it('stays within frame bounds', () => {
    const rect = calculateTextRect('Sample subtitle', 1920, 1080, settings);
    expect(rect.x).toBeGreaterThanOrEqual(0);
    expect(rect.y).toBeGreaterThanOrEqual(0);
    expect(rect.x + rect.w).toBeLessThanOrEqual(1920);
    expect(rect.y + rect.h).toBeLessThanOrEqual(1080);
  });

  it('centers horizontally', () => {
    const rect = calculateTextRect('Hi', 1920, 1080, settings);
    const centerX = rect.x + rect.w / 2;
    expect(centerX).toBeCloseTo(960, -1);
  });

  it('shifts horizontally by x_offset and stays inside the frame', () => {
    const centered = calculateTextRect('Hi there', 1920, 1080, settings);
    const shifted = calculateTextRect('Hi there', 1920, 1080, { ...settings, x_offset: -300 });
    expect(shifted.x).toBe(centered.x - 300);
    expect(shifted.w).toBe(centered.w);

    const pushed = calculateTextRect('Hi there', 1920, 1080, { ...settings, x_offset: 5000 });
    expect(pushed.x + pushed.w).toBe(1920);
    expect(pushed.w).toBe(centered.w);
  });

  it('keeps the anchored edge fixed as the line length changes', () => {
    const left = { ...settings, align: 'left' as const, x_offset: -700 };
    const short = calculateTextRect('Hi', 1920, 1080, left);
    const long = calculateTextRect('A much longer subtitle line', 1920, 1080, left);
    expect(short.x).toBe(260);
    expect(long.x).toBe(260);
    expect(long.w).toBeGreaterThan(short.w);

    const right = { ...settings, align: 'right' as const, x_offset: 700 };
    const r1 = calculateTextRect('Hi', 1920, 1080, right);
    const r2 = calculateTextRect('A much longer subtitle line', 1920, 1080, right);
    expect(r1.x + r1.w).toBe(1660);
    expect(r2.x + r2.w).toBe(1660);
  });

  it('handles multiline text height', () => {
    const single = calculateTextRect('Line', 1920, 1080, settings);
    const multi = calculateTextRect('Line\nLine', 1920, 1080, settings);
    expect(multi.h).toBeGreaterThan(single.h);
  });
});

describe('settingsFromRect', () => {
  it.each(['left', 'center', 'right'] as const)('puts the zone at the given box (%s)', (align) => {
    const rect = { x: 301, y: 610, w: 433, h: 87 };
    for (const text of ['Hello world', 'Two lines\nof text']) {
      const settings = { font_size: 30, align };
      const next = settingsFromRect(text, 1280, rect, settings);
      const result = calculateTextRect(text, 1280, 720, { ...settings, ...next });
      for (const key of ['x', 'y', 'w', 'h'] as const) expect(Math.abs(result[key] - rect[key])).toBeLessThanOrEqual(1);
    }
  });
});

describe('effectRect', () => {
  const rect = { x: 100, y: 500, w: 300, h: 50 };

  it('grows by the edge softness in blur mode', () => {
    expect(effectRect(rect, 1920, 1080, { mode: 'blur', feather: 40, font_size: 30 }))
      .toEqual({ x: 60, y: 460, w: 380, h: 130 });
  });

  it('grows by the text height in hybrid mode, whatever the softness', () => {
    expect(effectRect(rect, 1920, 1080, { mode: 'hybrid', feather: 40, font_size: 30 }))
      .toEqual({ x: 85, y: 458, w: 330, h: 134 });
  });

  it('stays inside the frame', () => {
    expect(effectRect(rect, 410, 560, { mode: 'blur', feather: 200, font_size: 30 }))
      .toEqual({ x: 0, y: 300, w: 410, h: 260 });
  });
});

describe('zone of a recognised cue', () => {
  const settings = { y: 900, font_size: 30, width_multiplier: 1, height_multiplier: 1.5 };

  it('surrounds the measured text, whatever the text length says', () => {
    expect(calculateTextRect('Hi', 1920, 1080, { ...settings, fit_padding: 10 }, [500, 960, 900, 40]))
      .toEqual({ x: 490, y: 950, w: 920, h: 60 });
  });

  it('stays inside the frame', () => {
    expect(calculateTextRect('Hi', 1920, 1080, { ...settings, fit_padding: 10 }, [2, 1045, 1915, 30]))
      .toEqual({ x: 0, y: 1035, w: 1920, h: 45 });
  });

  it('is estimated when fitting is off or the place is unknown', () => {
    const estimated = calculateTextRect('Hi', 1920, 1080, settings);
    expect(calculateTextRect('Hi', 1920, 1080, { ...settings, fit_text: false }, [500, 960, 900, 40])).toEqual(estimated);
    expect(estimated.y + estimated.h).toBe(900);
  });
});
