import { beforeEach, describe, expect, it } from 'vitest';
import { allTrackSettings, settingsForTrack, useBlurStore } from './blurStore';
import type { BlurSettings } from '../types';

const defaults: BlurSettings = {
  mode: 'hybrid', y: 900, x_offset: 0, align: 'center', font_size: 30, sigma: 5, feather: 40,
  width_multiplier: 1, height_multiplier: 1.5, encoder: 'auto',
};

const store = () => useBlurStore.getState();

describe('blurStore per-track settings', () => {
  beforeEach(() => {
    store().reset();
    store().setDefaultBlurSettings(defaults);
  });

  it('falls back to the defaults for untouched tracks', () => {
    expect(settingsForTrack(store(), 2)).toEqual(defaults);
  });

  it('edits one track without touching the others', () => {
    store().setTrackSettings(1, { y: 120, mode: 'blur' });
    expect(settingsForTrack(store(), 1)).toMatchObject({ y: 120, mode: 'blur' });
    expect(settingsForTrack(store(), 0)).toEqual(defaults);
    expect(allTrackSettings(store(), 3).map((s) => s.y)).toEqual([900, 120, 900]);
  });

  it('resets a single track to the defaults', () => {
    store().setTrackSettings(0, { sigma: 50 });
    store().setTrackSettings(1, { sigma: 70 });
    store().resetTrack(0);
    expect(settingsForTrack(store(), 0).sigma).toBe(5);
    expect(settingsForTrack(store(), 1).sigma).toBe(70);
  });
});

describe('look and zones', () => {
  it('share the look but keep a zone per track', () => {
    const store = useBlurStore.getState();
    store.reset();
    store.setTrackSettings(0, { y: 100 });
    store.setTrackSettings(1, { y: 200 });
    store.setShared({ mode: 'blur', sigma: 42 });
    const all = allTrackSettings(useBlurStore.getState(), 2);
    expect(all.map((s) => [s.y, s.mode, s.sigma])).toEqual([[100, 'blur', 42], [200, 'blur', 42]]);
  });

  it('remember placed zones when an earlier track is removed', () => {
    const store = useBlurStore.getState();
    store.reset();
    store.setPositioned(2, true);
    store.removeTrack(0);
    expect(useBlurStore.getState().positioned).toEqual([false, true]);
  });
});
