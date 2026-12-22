import { describe, expect, it } from 'vitest';
import { SIDE_LIMITS, useLayoutStore } from './layoutStore';
import { setWorkspaceMode } from './workspace';
import { useBlurStore } from './blurStore';
import { useVideoStore } from './videoStore';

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

describe('workspace mode', () => {
  it('maps each stage to exactly one of the existing flags', () => {
    setWorkspaceMode('blur');
    expect([useBlurStore.getState().isBlurMode, useVideoStore.getState().isPreviewMode]).toEqual([true, false]);
    setWorkspaceMode('edit');
    expect([useBlurStore.getState().isBlurMode, useVideoStore.getState().isPreviewMode]).toEqual([false, true]);
    setWorkspaceMode('ocr');
    expect([useBlurStore.getState().isBlurMode, useVideoStore.getState().isPreviewMode]).toEqual([false, false]);
  });
});
