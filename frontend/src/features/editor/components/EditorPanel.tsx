/**
 * Center column, the same on every stage: the frame and the timeline under it.
 */
import { useEffect, useRef } from 'react';
import { VideoCanvas } from './VideoCanvas';
import { usePlayer } from '../hooks/usePlayer';
import { Timeline } from '../../timeline';
import { useVideoStore } from '../../../store/videoStore';
import { useGlobalKeydown } from '../../../shared/lib';

export const EditorPanel = () => {
  const setCurrentFrame = useVideoStore((s) => s.setCurrentFrame);
  const player = usePlayer();

  // Browsers match :focus-visible on a clicked button as soon as a key is
  // pressed, so remember whether the focus was really moved with Tab.
  const tabbed = useRef(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Tab') tabbed.current = true;
    };
    const onPointer = () => { tabbed.current = false; };
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('pointerdown', onPointer, true);
    return () => {
      window.removeEventListener('keydown', onKey, true);
      window.removeEventListener('pointerdown', onPointer, true);
    };
  }, []);

  useGlobalKeydown((e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    // Arrows belong to a focused slider handle or panel divider.
    const onWidget = e.target instanceof HTMLElement && e.target.matches('[role="separator"]');
    if ((e.code === 'ArrowLeft' || e.code === 'ArrowRight') && !onWidget) {
      e.preventDefault();
      const last = (useVideoStore.getState().metadata?.total_frames ?? 1) - 1;
      const step = e.code === 'ArrowLeft' ? -1 : 1;
      setCurrentFrame((frame) => Math.max(0, Math.min(last, frame + step)));
    } else if (e.code === 'Space') {
      // A button reached with the keyboard keeps its own Space.
      if (tabbed.current && e.target instanceof HTMLElement && e.target.matches('button, summary')) return;
      e.preventDefault();
      if (!e.repeat) player.toggle();
    }
  });

  return (
    <div className="w-full h-full min-h-0 flex flex-col gap-3 p-4">
      <VideoCanvas player={player} />
      <Timeline
        isPlaying={player.isPlaying}
        onPlayPause={player.toggle}
        getPlaybackTime={player.getPlaybackTime}
        autoPause={player.autoPause}
        onAutoPauseChange={player.setAutoPause}
      />
    </div>
  );
};
