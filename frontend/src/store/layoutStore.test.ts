import { describe, expect, it } from 'vitest';
import { SIDE_LIMITS, useLayoutStore } from './layoutStore';

describe('layoutStore', () => {
  it('clamps the panel width to its limits', () => {
    useLayoutStore.getState().setSideWidth(10);
    expect(useLayoutStore.getState().sideWidth).toBe(SIDE_LIMITS.min);
    useLayoutStore.getState().setSideWidth(5000);
    expect(useLayoutStore.getState().sideWidth).toBe(SIDE_LIMITS.max);
  });

  it('persists the layout for the next session', () => {
    useLayoutStore.getState().setTimelineHeight(240);
    const saved = JSON.parse(localStorage.getItem('subvision_layout') ?? '{}');
    expect(saved.timelineHeight).toBe(240);
  });
});
