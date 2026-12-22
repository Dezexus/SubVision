import { useState, useRef, useLayoutEffect, useCallback, useEffect } from 'react';
import { maxZoom } from '../utils/timelineUtils';

const BUTTON_FACTOR = 2;
const WHEEL_FACTOR = 1.2;

/**
 * Multiplicative zoom anchored at a point, from the whole video down to single
 * frames, whatever the length of the video.
 */
export const useTimelineZoom = (scrollContainerRef: React.RefObject<HTMLDivElement | null>, totalFrames: number) => {
  const [zoomLevel, setZoomLevel] = useState(1);
  // Several wheel events can arrive before a render, so the latest target
  // lives here and each event builds on it.
  const target = useRef<{ zoom: number; scrollLeft: number | null }>({ zoom: 1, scrollLeft: null });

  useLayoutEffect(() => {
    if (target.current.scrollLeft !== null && scrollContainerRef.current) {
      scrollContainerRef.current.scrollLeft = target.current.scrollLeft;
      target.current.scrollLeft = null;
    }
  }, [zoomLevel, scrollContainerRef]);

  /** `anchorX` is the point of the view (px) that stays in place. */
  const zoomBy = useCallback((factor: number, anchorX: number) => {
    const container = scrollContainerRef.current;
    if (!container) return;
    const { zoom, scrollLeft } = target.current;
    const next = Math.min(Math.max(1, zoom * factor), maxZoom(totalFrames, container.clientWidth));
    if (next === zoom) return;
    target.current = {
      zoom: next,
      scrollLeft: Math.max(0, ((scrollLeft ?? container.scrollLeft) + anchorX) * (next / zoom) - anchorX),
    };
    setZoomLevel(next);
  }, [scrollContainerRef, totalFrames]);

  useEffect(() => {
    const container = scrollContainerRef.current;
    if (!container) return;

    const handleNativeWheel = (e: WheelEvent) => {
      if (e.ctrlKey) {
        e.preventDefault();
        zoomBy(e.deltaY > 0 ? 1 / WHEEL_FACTOR : WHEEL_FACTOR, e.clientX - container.getBoundingClientRect().left);
      } else if (e.deltaY && container.scrollWidth > container.clientWidth) {
        e.preventDefault();
        container.scrollLeft += e.deltaY;
      }
    };

    container.addEventListener('wheel', handleNativeWheel, { passive: false });
    return () => container.removeEventListener('wheel', handleNativeWheel);
  }, [zoomBy, scrollContainerRef]);

  /** `direction` > 0 zooms in, < 0 zooms out, 0 shows the whole video; `fraction` is the playhead position. */
  const handleZoomButton = (direction: number, fraction: number) => {
    const container = scrollContainerRef.current;
    if (!container) return;
    if (direction === 0) {
      zoomBy(0, 0);
      return;
    }
    // Around the playhead while it is in view, otherwise around the center.
    const playhead = fraction * container.scrollWidth - container.scrollLeft;
    const visible = playhead >= 0 && playhead <= container.clientWidth;
    zoomBy(direction > 0 ? BUTTON_FACTOR : 1 / BUTTON_FACTOR, visible ? playhead : container.clientWidth / 2);
  };

  return { zoomLevel, handleZoomButton };
};
