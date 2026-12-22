import { useCallback } from 'react';
import { translate } from '../i18n';
import { useProcessingStore } from '../store/processingStore';
import { useUIStore } from '../store/uiStore';
import { useVideoStore } from '../store/videoStore';

/** Adds an empty cue at a frame of a track and puts the cursor into its text field. */
export function useAddCue() {
  return useCallback((track: number, frame: number) => {
    const { metadata, setActiveTrack, setCurrentFrame } = useVideoStore.getState();
    const { addToast, setCueFilter, setFocusCueId } = useUIStore.getState();
    if (!metadata) return;
    const { fps, total_frames: total } = metadata;
    const id = useProcessingStore.getState().insertSubtitle(track, frame / fps, total / fps);
    if (typeof id === 'string') {
      addToast(translate(id === 'occupied' ? 'subtitles.addOccupied' : 'subtitles.addTight'));
      return;
    }
    setActiveTrack(track);
    setCurrentFrame(frame);
    setCueFilter('all');
    setFocusCueId(id);
  }, []);
}
