import { create } from 'zustand';

const STORAGE_KEY = 'subvision_layout';

export const SIDE_LIMITS = { min: 340, max: 640 } as const;

interface LayoutState {
  sideWidth: number;
  /** Height of the timeline track area in px; null = fit the rows. */
  timelineHeight: number | null;

  setSideWidth: (width: number) => void;
  setTimelineHeight: (height: number | null) => void;
}

type Persisted = Pick<LayoutState, 'sideWidth' | 'timelineHeight'>;

const defaults: Persisted = { sideWidth: 380, timelineHeight: null };

const clampWidth = (value: number) => Math.round(Math.min(SIDE_LIMITS.max, Math.max(SIDE_LIMITS.min, value)));

function load(): Persisted {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '{}') as Partial<Persisted>;
    return {
      sideWidth: clampWidth(Number(raw.sideWidth) || defaults.sideWidth),
      timelineHeight: typeof raw.timelineHeight === 'number' ? raw.timelineHeight : null,
    };
  } catch {
    return defaults;
  }
}

/** Panel sizes; per viewer, kept across reloads. */
export const useLayoutStore = create<LayoutState>((set) => ({
  ...load(),

  setSideWidth: (width) => set({ sideWidth: clampWidth(width) }),
  setTimelineHeight: (timelineHeight) => set({ timelineHeight }),
}));

useLayoutStore.subscribe(({ sideWidth, timelineHeight }) => {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ sideWidth, timelineHeight }));
  } catch {
    // Storage can be unavailable; the layout then resets on reload.
  }
});
