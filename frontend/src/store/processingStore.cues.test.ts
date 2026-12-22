import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useProcessingStore } from './processingStore';

const store = () => useProcessingStore.getState();

beforeEach(() => {
  vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => {}, removeItem: () => {} });
  useProcessingStore.setState({
    subtitles: [
      { id: 1, start: 1, end: 2, text: 'a', conf: 0.9 },
      { id: 2, start: 3, end: 4, text: 'b', conf: 0.9, track: 1 },
      { id: 3, start: 5, end: 6, text: 'c', conf: 0.9 },
    ],
    pastSubtitles: [], futureSubtitles: [], editPending: false,
  });
});

describe('insertSubtitle', () => {
  it('fills the gap up to the next cue of the same track', () => {
    const id = store().insertSubtitle(0, 4, 100);
    expect(store().subtitles.find((s) => s.id === id)).toMatchObject({ start: 4, end: 5, track: 0, text: '' });
    expect(store().subtitles.map((s) => s.start)).toEqual([1, 3, 4, 5]);
  });

  it('ignores cues of other tracks and stops at the end of the video', () => {
    expect(store().insertSubtitle(0, 3, 100)).toBe(4);
    const id = store().insertSubtitle(1, 9, 10);
    expect(store().subtitles.find((s) => s.id === id)?.end).toBe(10);
  });

  it('refuses without touching the history', () => {
    expect(store().insertSubtitle(0, 1.5, 100)).toBe('occupied');
    expect(store().insertSubtitle(0, 4.9, 100)).toBe('tight');
    expect(store().pastSubtitles).toHaveLength(0);
  });
});

describe('confirmSubtitle and clearSubtitles', () => {
  it('are undoable', () => {
    store().confirmSubtitle(1);
    expect(store().subtitles[0].verified).toBe(true);
    store().clearSubtitles();
    expect(store().subtitles).toHaveLength(0);
    store().undo();
    store().undo();
    expect(store().subtitles).toHaveLength(3);
    expect(store().subtitles[0].verified).toBeUndefined();
  });
});
