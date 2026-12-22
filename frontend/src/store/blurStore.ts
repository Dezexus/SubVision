import { create } from 'zustand';
import type { BlurSettings } from '../types';

/** Placeholder until blur-defaults loads from backend (matches domain/models.py). */
const placeholderBlurSettings: BlurSettings = {
  mode: 'hybrid',
  fit_text: true,
  fit_padding: 8,
  y: 0,
  x_offset: 0,
  align: 'center',
  font_size: 30,
  sigma: 15,
  feather: 40,
  width_multiplier: 1.0,
  height_multiplier: 1.5,
  encoder: 'auto',
  quality: 'normal',
};

export interface BlurState {
  isBlurMode: boolean;
  /** Settings per subtitle track; a missing entry falls back to the defaults. */
  trackSettings: BlurSettings[];
  defaultBlurSettings: BlurSettings | null;
  blurPreviewUrl: string | null;
  /** Method, look and output quality: one choice for every track. */
  shared: SharedBlurSettings;
  /** Tracks whose zone the user placed; the others follow their region. */
  positioned: boolean[];
}

export type SharedBlurSettings = Partial<Pick<BlurSettings, 'mode' | 'sigma' | 'feather' | 'quality'>>;

export interface BlurActions {
  setBlurMode: (isActive: boolean) => void;
  setTrackSettings: (track: number, settings: Partial<BlurSettings>) => void;
  /** Store server defaults and reset every track to them. */
  setDefaultBlurSettings: (settings: BlurSettings) => void;
  resetTrack: (track: number) => void;
  /** Drop a track's settings; later tracks shift down. */
  removeTrack: (track: number) => void;
  setBlurPreviewUrl: (url: string | null) => void;
  setShared: (settings: SharedBlurSettings) => void;
  setPositioned: (track: number, value: boolean) => void;
  reset: () => void;
}

type Store = BlurState & BlurActions;

export type TrackSettingsSource = Pick<BlurState, 'trackSettings' | 'defaultBlurSettings' | 'shared'>;

const baseSettings = (state: TrackSettingsSource): BlurSettings =>
  state.defaultBlurSettings ?? placeholderBlurSettings;

/** Effective settings of a track: its own zone plus the shared look. */
export const settingsForTrack = (state: TrackSettingsSource, track: number): BlurSettings => ({
  ...(state.trackSettings[track] ?? baseSettings(state)),
  ...state.shared,
});

/** Settings for tracks 0..count-1, as the render request expects. */
export const allTrackSettings = (state: TrackSettingsSource, count: number): BlurSettings[] =>
  Array.from({ length: Math.max(1, count) }, (_, track) => settingsForTrack(state, track));

export const useBlurStore = create<Store>((set) => ({
  isBlurMode: false,
  trackSettings: [],
  defaultBlurSettings: null,
  blurPreviewUrl: null,
  shared: {},
  positioned: [],

  setBlurMode: (isActive) => set({ isBlurMode: isActive, blurPreviewUrl: null }),

  setTrackSettings: (track, updates) =>
    set((state) => {
      const trackSettings = [...state.trackSettings];
      for (let i = trackSettings.length; i <= track; i++) trackSettings[i] = { ...baseSettings(state) };
      trackSettings[track] = { ...trackSettings[track], ...updates };
      return { trackSettings, blurPreviewUrl: null };
    }),

  setDefaultBlurSettings: (settings) =>
    set({ defaultBlurSettings: settings, trackSettings: [], shared: {}, positioned: [], blurPreviewUrl: null }),

  resetTrack: (track) =>
    set((state) => {
      if (track >= state.trackSettings.length) return {};
      const trackSettings = [...state.trackSettings];
      trackSettings[track] = { ...baseSettings(state) };
      return { trackSettings, blurPreviewUrl: null };
    }),

  removeTrack: (track) =>
    set((state) => ({
      trackSettings: state.trackSettings.filter((_, i) => i !== track),
      positioned: Array.from(state.positioned, Boolean).filter((_, i) => i !== track),
      blurPreviewUrl: null,
    })),

  setBlurPreviewUrl: (url) => set({ blurPreviewUrl: url }),

  setShared: (updates) =>
    set((state) => ({ shared: { ...state.shared, ...updates }, blurPreviewUrl: null })),

  setPositioned: (track, value) =>
    set((state) => {
      const positioned = [...state.positioned];
      positioned[track] = value;
      return { positioned };
    }),

  reset: () =>
    set({
      isBlurMode: false,
      trackSettings: [],
      defaultBlurSettings: null,
      shared: {},
      positioned: [],
      blurPreviewUrl: null,
    }),
}));
