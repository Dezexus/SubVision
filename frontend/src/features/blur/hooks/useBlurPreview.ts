import { useState, useEffect, useRef, useMemo } from 'react';
import axios from 'axios';
import { api } from '../../../shared/api';
import { trackOf } from '../../../shared/lib';
import { settingsForTrack, type TrackSettingsSource } from '../../../store/blurStore';
import type { VideoMetadata, BlurSettings, Roi, SubtitleItem } from '../../../types';

const MAX_BLUR_CACHE = 30;
const blurCache = new Map<string, string>();

interface PreviewCue {
  text: string;
  settings: BlurSettings;
  box?: Roi;
  start: number;
  end: number;
  /** Times of the track's other cues close by: the server looks for a frame without text between them. */
  nearby: [number, number][];
}

/** How far around a cue the server may look for such a frame, in seconds, with a margin. */
const NEARBY_SEC = 2;

/** Preview of the current frame. The server draws it with the code of the render, so both look the same. */
export const useBlurPreview = (
  metadata: VideoMetadata | null,
  trackState: TrackSettingsSource,
  subtitles: SubtitleItem[],
  currentFrameIndex: number,
  setBlurPreviewUrl: (url: string | null) => void
) => {
  const [isPreviewUpdating, setIsPreviewUpdating] = useState(false);
  const debounceTimerRef = useRef<NodeJS.Timeout | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  // Active cues with their track settings, as a string key: editing an unrelated
  // subtitle or another track's settings does not restart the preview request.
  const time = metadata ? currentFrameIndex / metadata.fps : 0;
  const cuesKey = useMemo(
    () => JSON.stringify(
      subtitles
        .filter((s) => time >= s.start && time <= s.end && s.text?.trim())
        .map((s): PreviewCue => ({
          text: s.text.trim(),
          settings: settingsForTrack(trackState, trackOf(s)),
          box: s.box,
          start: s.start,
          end: s.end,
          nearby: subtitles
            .filter((o) => o !== s && trackOf(o) === trackOf(s) && o.text?.trim() && o.end > s.start - NEARBY_SEC && o.start < s.end + NEARBY_SEC)
            .map((o): [number, number] => [o.start, o.end]),
        })),
    ),
    [subtitles, time, trackState],
  );

  useEffect(() => {
    blurCache.forEach(url => URL.revokeObjectURL(url));
    blurCache.clear();
  }, [metadata?.filename]);

  useEffect(() => {
    if (!metadata) return;

    let isActive = true;

    if (debounceTimerRef.current) {
      clearTimeout(debounceTimerRef.current);
    }
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }

    const cues: PreviewCue[] = JSON.parse(cuesKey);
    const cacheKey = `${metadata.filename}_${currentFrameIndex}_${cuesKey}`;

    if (blurCache.has(cacheKey)) {
      const url = blurCache.get(cacheKey)!;
      blurCache.delete(cacheKey);
      blurCache.set(cacheKey, url);
      setBlurPreviewUrl(url);
      setIsPreviewUpdating(false);
      return;
    }

    // Never show the preview of another frame or of old settings.
    setBlurPreviewUrl(null);
    setIsPreviewUpdating(true);

    debounceTimerRef.current = setTimeout(async () => {
      const abortController = new AbortController();
      abortControllerRef.current = abortController;

      try {
        const url = await api.getBlurPreview({
          filename: metadata.filename,
          frame_index: currentFrameIndex,
          cues: cues.map(({ settings, ...cue }) => ({ ...cue, blur_settings: settings })),
        }, abortController.signal);

        if (isActive) {
          if (blurCache.size >= MAX_BLUR_CACHE) {
            const firstKey = blurCache.keys().next().value;
            if (firstKey) {
              const oldUrl = blurCache.get(firstKey);
              if (oldUrl) URL.revokeObjectURL(oldUrl);
              blurCache.delete(firstKey);
            }
          }
          blurCache.set(cacheKey, url);
          setBlurPreviewUrl(url);
        } else {
          URL.revokeObjectURL(url);
        }
      } catch (e) {
        if (axios.isCancel(e)) {
          return;
        }
        console.error(e);
      } finally {
        if (isActive) {
          setIsPreviewUpdating(false);
        }
      }
    }, 500);

    return () => {
      isActive = false;
      if (debounceTimerRef.current) {
        clearTimeout(debounceTimerRef.current);
      }
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
    };
  }, [currentFrameIndex, metadata, cuesKey, setBlurPreviewUrl]);

  return { isPreviewUpdating };
};
