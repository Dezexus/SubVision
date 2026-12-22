import { create } from 'zustand';
import type { Roi, SubtitleItem } from '../types';
import { trackOf } from '../shared/lib/tracks';

const HISTORY_LIMIT = 50;
const NEW_CUE_SECONDS = 2;
const MIN_NEW_CUE_SECONDS = 0.2;
const STORAGE_KEY = 'subvision_subtitles';
let persistTimer: ReturnType<typeof setTimeout> | undefined;

function persistSubtitles(subtitles: SubtitleItem[]): void {
  if (persistTimer !== undefined) clearTimeout(persistTimer);
  persistTimer = setTimeout(() => {
    persistTimer = undefined;
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(subtitles));
    } catch (error) {
      console.warn('Failed to persist subtitles', error);
    }
  }, 200);
}

function removePersistedSubtitles(): void {
  if (persistTimer !== undefined) {
    clearTimeout(persistTimer);
    persistTimer = undefined;
  }
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch (error) {
    console.warn('Failed to clear persisted subtitles', error);
  }
}

/** Smallest box around two; unknown if either is. */
function unionBox(a: Roi | undefined, b: Roi | undefined): Roi | undefined {
  if (!a || !b) return undefined;
  const x = Math.min(a[0], b[0]);
  const y = Math.min(a[1], b[1]);
  return [x, y, Math.max(a[0] + a[2], b[0] + b[2]) - x, Math.max(a[1] + a[3], b[1] + b[3]) - y];
}

export type SubtitlePatch = Partial<Omit<SubtitleItem, 'id'>>;

interface ProcessingState {
  subtitles: SubtitleItem[];
  pastSubtitles: SubtitleItem[][];
  futureSubtitles: SubtitleItem[][];
  /** Set by `beginEdit`; the next `updateSubtitle` records one history step. */
  editPending: boolean;

  isProcessing: boolean;
  activeOcrJobId: string | null;
  activeBlurJobId: string | null;
  stoppedJobId: string | null;
  renderedVideoUrl: string | null;

  progress: { current: number; total: number; eta: string };

  /** Server result: replaces the list and starts a fresh undo history. */
  setSubtitles: (subs: SubtitleItem[]) => void;
  /** User action (SRT import): replaces one track's cues as one undoable step. */
  importSubtitles: (subs: SubtitleItem[], track?: number) => void;
  addSubtitle: (sub: SubtitleItem) => void;
  /** User edit: patches the current item by id and marks it edited. */
  updateSubtitle: (id: number, patch: SubtitlePatch) => void;
  /** The text of a doubtful cue is right as it is. */
  confirmSubtitle: (id: number) => void;
  /**
   * New empty cue at `start`, up to 2 s long, ending before the next cue of the
   * track and `limit`. Returns its id, or why there is no room.
   */
  insertSubtitle: (track: number, start: number, limit: number) => number | 'occupied' | 'tight';
  /** Drop every cue as one undoable step (a new recognition starts). */
  clearSubtitles: () => void;
  deleteSubtitle: (id: number) => void;
  /** Drop a track's cues and shift later tracks down (one undoable step). */
  removeTrack: (track: number) => void;
  /** Merge a cue with the next cue of the same track. */
  mergeSubtitles: (id: number) => void;

  setProcessing: (processing: boolean) => void;
  setActiveOcrJobId: (id: string | null) => void;
  setActiveBlurJobId: (id: string | null) => void;
  setStoppedJobId: (id: string | null) => void;
  setRenderedVideoUrl: (url: string | null) => void;

  undo: () => void;
  redo: () => void;
  saveHistory: () => void;
  /** Start a continuous edit (focus, drag); history is saved on the first actual change. */
  beginEdit: () => void;
  endEdit: () => void;

  restoreFromStorage: () => void;
  reset: () => void;

  updateProgress: (current: number, total: number, eta?: string) => void;
}

const initialState = {
  subtitles: [] as SubtitleItem[],
  pastSubtitles: [] as SubtitleItem[][],
  futureSubtitles: [] as SubtitleItem[][],
  editPending: false,
  isProcessing: false,
  activeOcrJobId: null,
  activeBlurJobId: null,
  stoppedJobId: null,
  renderedVideoUrl: null,
  progress: { current: 0, total: 0, eta: '' },
};

export const useProcessingStore = create<ProcessingState>()((set, get) => ({
  ...initialState,

  saveHistory: () => {
    set((state) => ({
      pastSubtitles: [...state.pastSubtitles, state.subtitles].slice(-HISTORY_LIMIT),
      futureSubtitles: [],
      editPending: false,
    }));
  },

  beginEdit: () => set({ editPending: true }),
  endEdit: () => set({ editPending: false }),

  setSubtitles: (subs) => {
    set({ subtitles: subs, pastSubtitles: [], futureSubtitles: [], editPending: false });
    persistSubtitles(subs);
  },

  importSubtitles: (subs, track = 0) => {
    get().saveHistory();
    const kept = get().subtitles.filter((s) => trackOf(s) !== track);
    // Imported IDs restart at 1 and would collide with the other tracks.
    let nextId = kept.reduce((max, s) => Math.max(max, s.id), 0) + 1;
    const imported = subs.map((s) => ({ ...s, id: nextId++, track }));
    const merged = [...kept, ...imported].sort((a, b) => a.start - b.start);
    set({ subtitles: merged });
    persistSubtitles(merged);
  },

  addSubtitle: (sub) => {
    set((state) => ({ subtitles: [...state.subtitles, sub] }));
    persistSubtitles(get().subtitles);
  },

  updateSubtitle: (id, patch) => {
    if (!get().subtitles.some((s) => s.id === id)) return;
    if (get().editPending) get().saveHistory();
    const newSubs = get().subtitles.map((s) =>
      s.id === id ? { ...s, ...patch, isEdited: true } : s,
    );
    set({ subtitles: newSubs });
    persistSubtitles(newSubs);
  },

  confirmSubtitle: (id) => {
    get().saveHistory();
    const newSubs = get().subtitles.map((s) => (s.id === id ? { ...s, verified: true } : s));
    set({ subtitles: newSubs });
    persistSubtitles(newSubs);
  },

  insertSubtitle: (track, start, limit) => {
    const subs = get().subtitles;
    const own = subs.filter((s) => trackOf(s) === track);
    if (own.some((s) => start >= s.start && start < s.end)) return 'occupied';
    const end = own.reduce((min, s) => (s.start > start ? Math.min(min, s.start) : min), Math.min(start + NEW_CUE_SECONDS, limit));
    if (end - start < MIN_NEW_CUE_SECONDS) return 'tight';

    get().saveHistory();
    const id = subs.reduce((max, s) => Math.max(max, s.id), 0) + 1;
    const newSubs = [...subs, { id, track, start, end, text: '', conf: 1, isEdited: true }]
      .sort((a, b) => a.start - b.start);
    set({ subtitles: newSubs });
    persistSubtitles(newSubs);
    return id;
  },

  clearSubtitles: () => {
    if (get().subtitles.length === 0) return;
    get().saveHistory();
    set({ subtitles: [] });
    persistSubtitles([]);
  },

  deleteSubtitle: (id) => {
    get().saveHistory();
    const newSubs = get().subtitles.filter((s) => s.id !== id);
    set({ subtitles: newSubs });
    persistSubtitles(newSubs);
  },

  removeTrack: (track) => {
    const subs = get().subtitles;
    if (!subs.some((s) => trackOf(s) >= track)) return;
    if (subs.some((s) => trackOf(s) === track)) get().saveHistory();
    const newSubs = subs
      .filter((s) => trackOf(s) !== track)
      .map((s) => (trackOf(s) > track ? { ...s, track: trackOf(s) - 1 } : s));
    set({ subtitles: newSubs });
    persistSubtitles(newSubs);
  },

  mergeSubtitles: (id) => {
    const subs = get().subtitles;
    const index = subs.findIndex((s) => s.id === id);
    if (index < 0) return;
    const curr = subs[index];
    const nextIndex = subs.findIndex((s, i) => i > index && trackOf(s) === trackOf(curr));
    if (nextIndex < 0) return;

    get().saveHistory();
    const next = subs[nextIndex];

    const merged = {
      ...curr,
      end: next.end,
      text: `${curr.text} ${next.text}`.trim(),
      box: unionBox(curr.box, next.box),
      isEdited: true,
    };

    const newSubs = subs
      .map((s, i) => (i === index ? merged : s))
      .filter((_, i) => i !== nextIndex);

    set({ subtitles: newSubs });
    persistSubtitles(newSubs);
  },

  setProcessing: (isProcessing) => set({ isProcessing }),
  setActiveOcrJobId: (activeOcrJobId) => set({ activeOcrJobId }),
  setActiveBlurJobId: (activeBlurJobId) => set({ activeBlurJobId }),
  setStoppedJobId: (stoppedJobId) => set({ stoppedJobId }),
  setRenderedVideoUrl: (renderedVideoUrl) => set({ renderedVideoUrl }),

  updateProgress: (current, total, eta = '') => set({ progress: { current, total, eta } }),

  undo: () => {
    const { pastSubtitles, subtitles, futureSubtitles } = get();
    if (pastSubtitles.length === 0) return;

    const previous = pastSubtitles[pastSubtitles.length - 1];
    set({
      subtitles: previous,
      pastSubtitles: pastSubtitles.slice(0, -1),
      futureSubtitles: [subtitles, ...futureSubtitles].slice(0, HISTORY_LIMIT),
    });
    persistSubtitles(previous);
  },

  redo: () => {
    const { pastSubtitles, subtitles, futureSubtitles } = get();
    if (futureSubtitles.length === 0) return;

    const next = futureSubtitles[0];
    set({
      subtitles: next,
      pastSubtitles: [...pastSubtitles, subtitles].slice(-HISTORY_LIMIT),
      futureSubtitles: futureSubtitles.slice(1),
    });
    persistSubtitles(next);
  },

  restoreFromStorage: () => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed)) {
          set({ subtitles: parsed, pastSubtitles: [], futureSubtitles: [] });
        }
      }
    } catch (e) {
      console.error('Failed to restore subtitles', e);
    }
  },

  reset: () => {
    set({ ...initialState, progress: { current: 0, total: 0, eta: '' } });
    removePersistedSubtitles();
  },
}));
