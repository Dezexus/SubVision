import { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import { api } from '../../../shared/api';
import type { VideoMetadata } from '../../../types';
import { useVideoStore } from '../../../store/videoStore';
import { closeFrameDecoder, decodeFrame } from '../lib/frameDecoder';
import { useUIStore } from '../../../store/uiStore';
import { translate } from '../../../i18n';

const MAX_FRAME_CACHE = 50;
const frameCache = new Map<string, string>();

export const clearFrameCache = () => {
  frameCache.forEach(url => URL.revokeObjectURL(url));
  frameCache.clear();
  closeFrameDecoder();
};

/** Decode in the browser, or ask the server when this browser cannot. */
async function loadFrame(metadata: VideoMetadata, frameIndex: number, signal: AbortSignal): Promise<string> {
  const blob = await decodeFrame(metadata, useVideoStore.getState().file, frameIndex, signal);
  return blob ? URL.createObjectURL(blob) : api.getFrameBlob(metadata.filename, frameIndex, signal);
}

/** Still image of a frame. `enabled` is off during playback, when the player shows the picture. */
export const useVideoFrame = (metadata: VideoMetadata | null, currentFrameIndex: number, enabled = true) => {
  /** Index of the frame that `imgSrc` shows. */
  const [readyFrame, setReadyFrame] = useState<number | null>(null);
  const [imgSrc, setImgSrc] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const debounceTimerRef = useRef<NodeJS.Timeout | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const videoExpiredRef = useRef(false);
  const addToast = useUIStore((s) => s.addToast);

  useEffect(() => {
    clearFrameCache();
    videoExpiredRef.current = false;
  }, [metadata?.filename]);

  useEffect(() => {
    if (!metadata) {
      setImgSrc(null);
      setError(null);
      return;
    }

    if (!enabled) return;

    const cacheKey = `${metadata.filename}_${currentFrameIndex}`;

    if (frameCache.has(cacheKey)) {
      const url = frameCache.get(cacheKey)!;
      frameCache.delete(cacheKey);
      frameCache.set(cacheKey, url);
      setImgSrc(url);
      setReadyFrame(currentFrameIndex);
      setIsLoading(false);
      setError(null);
      return;
    }

    if (debounceTimerRef.current) {
       clearTimeout(debounceTimerRef.current);
    }
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }

    let isActive = true;
    setError(null);

    debounceTimerRef.current = setTimeout(async () => {
      if (!isActive || videoExpiredRef.current) {
        if (videoExpiredRef.current) {
          setError(translate('editor.videoUnavailable'));
          setIsLoading(false);
        }
        return;
      }

      const abortController = new AbortController();
      abortControllerRef.current = abortController;
      setIsLoading(true);

      try {
        const url = await loadFrame(metadata, currentFrameIndex, abortController.signal);
        if (isActive && url) {
          if (frameCache.size >= MAX_FRAME_CACHE) {
            const firstKey = frameCache.keys().next().value;
            if (firstKey) {
              const oldUrl = frameCache.get(firstKey);
              if (oldUrl) URL.revokeObjectURL(oldUrl);
              frameCache.delete(firstKey);
            }
          }
          frameCache.set(cacheKey, url);
          setImgSrc(url);
          setReadyFrame(currentFrameIndex);
          setError(null);
        } else if (url) {
          URL.revokeObjectURL(url);
        }
      } catch (err: unknown) {
        if (!isActive) return;
        if (abortController.signal.aborted || axios.isCancel(err)) return;

        const typedErr = err as { response?: { status?: number; data?: { detail?: string } }; message?: string };
        if (typedErr.response && typedErr.response.status === 404) {
          videoExpiredRef.current = true;
          addToast(translate('toasts.videoExpired'), 'error');
          setError(translate('editor.videoUnavailable'));
        } else {
          const msg = typedErr.response?.data?.detail || typedErr.message || translate('toasts.frameLoadFailed');
          setError(msg);
          console.error('Frame fetch error:', err);
        }
      } finally {
        if (isActive) setIsLoading(false);
      }
    }, 80);

    return () => {
      isActive = false;
      if (debounceTimerRef.current) clearTimeout(debounceTimerRef.current);
      if (abortControllerRef.current) abortControllerRef.current.abort();
    };
  }, [currentFrameIndex, metadata, enabled, addToast]);

  return { imgSrc, readyFrame, isLoading, error };
};