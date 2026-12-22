import { useCallback, useEffect, useRef, useState } from 'react';
import { API_BASE } from '../../../shared/api';
import { subtitleAt } from '../../../shared/lib';
import { translate } from '../../../i18n';
import { useProcessingStore } from '../../../store/processingStore';
import { useUIStore } from '../../../store/uiStore';
import { useVideoStore } from '../../../store/videoStore';

/** How often playback updates the current frame in the store. */
const SYNC_INTERVAL_MS = 100;

function currentFrameOf(video: HTMLVideoElement): number {
  const metadata = useVideoStore.getState().metadata;
  if (!metadata) return 0;
  return Math.max(0, Math.min(metadata.total_frames - 1, Math.floor(video.currentTime * metadata.fps + 0.01)));
}

/**
 * Playback on top of the store's current frame. The store is the source of
 * truth: playing moves it forward, and any other change of the current frame
 * (a click on the timeline, a step, a jump to a cue) pauses the player.
 */
export function usePlayer() {
  const videoRef = useRef<HTMLVideoElement>(null);
  const file = useVideoStore((s) => s.file);
  const filename = useVideoStore((s) => s.metadata?.filename);

  const volume = useVideoStore((s) => s.previewVolume);

  const [src, setSrc] = useState<string>();
  const [isPlaying, setIsPlaying] = useState(false);
  /** Frame the paused player stands on: it stays visible until the still image is ready. */
  const [heldFrame, setHeldFrame] = useState<number | null>(null);
  const [autoPause, setAutoPause] = useState(false);

  const playing = useRef(false);
  const syncedFrame = useRef(-1);

  useEffect(() => {
    if (!filename) return;
    const url = file ? URL.createObjectURL(file) : `${API_BASE}/api/video/download/${encodeURIComponent(filename)}`;
    // The object URL is an external browser resource.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSrc(url);
    return () => {
      if (file) URL.revokeObjectURL(url);
    };
  }, [file, filename]);

  useEffect(() => {
    if (videoRef.current) videoRef.current.volume = volume;
  }, [volume]);

  const stopAt = useCallback((frame: number) => {
    playing.current = false;
    setHeldFrame(frame);
    setIsPlaying(false);
  }, []);

  const toggle = useCallback(() => {
    const video = videoRef.current;
    const { metadata, currentFrameIndex } = useVideoStore.getState();
    if (!video || !metadata) return;
    if (!video.paused) {
      video.pause();
      return;
    }
    const from = currentFrameIndex >= metadata.total_frames - 1 ? 0 : currentFrameIndex;
    // Just inside the frame, so rounding cannot land on the previous one.
    video.currentTime = from === 0 ? 0 : (from + 0.05) / metadata.fps;
    video.play().catch((e: unknown) => {
      if (e instanceof DOMException && e.name === 'AbortError') return;
      useUIStore.getState().addToast(translate('editor.cannotPlay'), 'error');
    });
  }, []);

  const onPlaying = useCallback(() => {
    const video = videoRef.current;
    if (!video || playing.current) return;
    playing.current = true;
    syncedFrame.current = currentFrameOf(video);
    useVideoStore.getState().setCurrentFrame(syncedFrame.current);
    setIsPlaying(true);
  }, []);

  const onPause = useCallback(() => {
    const video = videoRef.current;
    if (!video || !playing.current) return;
    const frame = currentFrameOf(video);
    syncedFrame.current = frame;
    useVideoStore.getState().setCurrentFrame(frame);
    stopAt(frame);
  }, [stopAt]);

  // Someone else moved the current frame: stop there.
  useEffect(() => useVideoStore.subscribe((state, prev) => {
    if (!playing.current || state.currentFrameIndex === prev.currentFrameIndex) return;
    if (state.currentFrameIndex === syncedFrame.current) return;
    const video = videoRef.current;
    stopAt(state.currentFrameIndex);
    if (video && state.metadata) {
      video.pause();
      video.currentTime = (state.currentFrameIndex + 0.05) / state.metadata.fps;
    }
  }), [stopAt]);

  useEffect(() => {
    if (!isPlaying) return;
    let request = 0;
    let lastSync = 0;
    let lastTime = videoRef.current?.currentTime ?? 0;
    const tick = (now: number) => {
      const video = videoRef.current;
      if (video && playing.current && now - lastSync >= SYNC_INTERVAL_MS) {
        lastSync = now;
        const time = video.currentTime;
        syncedFrame.current = currentFrameOf(video);
        useVideoStore.getState().setCurrentFrame(syncedFrame.current);
        if (autoPause) {
          const cue = subtitleAt(useProcessingStore.getState().subtitles, time, useVideoStore.getState().activeTrack);
          const middle = cue ? (cue.start + cue.end) / 2 : Infinity;
          if (time >= middle && lastTime < middle) video.pause();
        }
        lastTime = time;
      }
      request = requestAnimationFrame(tick);
    };
    request = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(request);
  }, [isPlaying, autoPause]);

  const getPlaybackTime = useCallback(() => videoRef.current?.currentTime ?? 0, []);

  return { videoRef, src, isPlaying, heldFrame, autoPause, setAutoPause, toggle, onPlaying, onPause, getPlaybackTime };
}

export type Player = ReturnType<typeof usePlayer>;
