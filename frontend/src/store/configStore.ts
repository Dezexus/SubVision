import { create } from 'zustand';
import type { OcrSettings } from '../types';

interface ConfigState {
  config: OcrSettings;
  defaultsApplied: boolean;
  setConfig: (newConfig: Partial<OcrSettings>) => void;
  /** Take the server defaults, once per page load: later calls keep the user's choices. */
  applyDefaults: (defaults: OcrSettings) => void;
}

export const defaultConfig: OcrSettings = {
  preset: '⚖️ Balance',
  languages: 'en',
  step: 3,
  conf_threshold: 85,
  smart_skip: true,
  motion_mse_thresh: 22,
  gap_tolerance: 3,
};

export const useConfigStore = create<ConfigState>((set) => ({
  config: defaultConfig,
  defaultsApplied: false,
  setConfig: (newConfig) =>
    set((state) => ({ config: { ...state.config, ...newConfig } })),
  applyDefaults: (defaults) =>
    set((state) => (state.defaultsApplied ? {} : { config: { ...state.config, ...defaults }, defaultsApplied: true })),
}));
