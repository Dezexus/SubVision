import React, { useState, useMemo, useRef, useEffect, useLayoutEffect } from 'react';
import { useVideoStore } from '../../../store/videoStore';
import { useProcessingStore } from '../../../store/processingStore';
import { useLayoutStore } from '../../../store/layoutStore';
import { useWorkspaceMode } from '../../../store/workspace';
import { formatDuration, formatRulerTime, layoutTimeline, MIN_FRAME_TICK_PX, rulerStep } from '../utils/timelineUtils';
import { useTimelineZoom } from '../hooks/useTimelineZoom';
import { useSubtitleDrag } from '../hooks/useSubtitleDrag';
import { TransportBar } from './TransportBar';
import { TrackGutter } from './TrackGutter';
import { ROW_HEIGHT, SubtitleClip } from './SubtitleClip';
import { cn, countTracks, formatTimeDisplay, isLetterKey, subtitleAt, trackOf, useGlobalKeydown } from '../../../shared/lib';
import { useAddCue } from '../../../hooks/useAddCue';
import { ResizeHandle } from '../../../shared/ui';
import { useTranslation } from '../../../i18n';

const RULER_HEIGHT = 24;
const SCROLLBAR_PAD = 10;
const MIN_ROW_HEIGHT = 34;
const MAX_ROW_HEIGHT = 120;
const MAX_AREA_HEIGHT = 480;
const MIN_CUE_SECONDS = 0.05;

interface TimelineProps {
  isPlaying: boolean;
  onPlayPause: () => void;
  /** Live playback position; the playhead follows it every animation frame. */
  getPlaybackTime: () => number;
  autoPause: boolean;
  onAutoPauseChange: (value: boolean) => void;
}

/** Tracks with their cues, the playhead and the transport controls. */
export const Timeline: React.FC<TimelineProps> = ({ isPlaying, onPlayPause, getPlaybackTime, autoPause, onAutoPauseChange }) => {
  const { t } = useTranslation();
  const metadata = useVideoStore((s) => s.metadata);
  const currentFrameIndex = useVideoStore((s) => s.currentFrameIndex);
  const setCurrentFrame = useVideoStore((s) => s.setCurrentFrame);
  const activeTrack = useVideoStore((s) => s.activeTrack);
  const setActiveTrack = useVideoStore((s) => s.setActiveTrack);
  const regionCount = useVideoStore((s) => s.rois.length);
  const subtitles = useProcessingStore((s) => s.subtitles);
  const storedHeight = useLayoutStore((s) => s.timelineHeight);
  const setTimelineHeight = useLayoutStore((s) => s.setTimelineHeight);
  const editable = useWorkspaceMode() === 'edit';
  const addCue = useAddCue();

  const rootRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const playheadRef = useRef<HTMLDivElement>(null);
  const resizeBase = useRef(0);

  const [isSnapping, setIsSnapping] = useState(true);
  const [hoveredId, setHoveredId] = useState<number | null>(null);
  // Tooltip anchor: above the hovered clip, relative to the timeline box.
  const [hoverAnchor, setHoverAnchor] = useState({ x: 0, y: 0 });
  const [viewport, setViewport] = useState({ width: 0, scrollLeft: 0 });

  const { draggedEdge, handleEdgeMouseDown } = useSubtitleDrag(scrollRef, isSnapping);

  const fps = metadata?.fps || 25;
  const totalFrames = metadata?.total_frames ?? 1;
  const { zoomLevel, handleZoomButton } = useTimelineZoom(scrollRef, totalFrames);
  const duration = Math.max(totalFrames / fps, 0.001);
  const currentTime = currentFrameIndex / fps;
  const trackCount = countTracks(regionCount, subtitles);

  // At rest the playhead sits at the current time (set here, not via React
  // style, so the live loop below can own it while playing).
  useLayoutEffect(() => {
    if (!isPlaying && playheadRef.current) playheadRef.current.style.left = `${(currentTime / duration) * 100}%`;
  }, [isPlaying, currentTime, duration]);

  // Stepping by frames or jumping to a cue must not leave the playhead off screen.
  useEffect(() => {
    const scroller = scrollRef.current;
    if (isPlaying || !scroller || scroller.scrollWidth <= scroller.clientWidth) return;
    const x = (currentTime / duration) * scroller.scrollWidth;
    if (x < scroller.scrollLeft || x > scroller.scrollLeft + scroller.clientWidth - 2) {
      scroller.scrollLeft = x - scroller.clientWidth / 2;
    }
  }, [isPlaying, currentTime, duration]);

  // While playing: move every frame from the video clock, and keep the
  // playhead in view when zoomed in by paging the scroll forward.
  useEffect(() => {
    if (!isPlaying) return;
    let frame = 0;
    const tick = () => {
      const scroller = scrollRef.current;
      const fraction = Math.min(1, Math.max(0, getPlaybackTime() / duration));
      if (playheadRef.current) playheadRef.current.style.left = `${fraction * 100}%`;
      if (scroller && scroller.scrollWidth > scroller.clientWidth) {
        const x = fraction * scroller.scrollWidth;
        const view = scroller.clientWidth;
        if (x < scroller.scrollLeft || x > scroller.scrollLeft + view * 0.9) scroller.scrollLeft = x - view * 0.1;
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [isPlaying, getPlaybackTime, duration]);

  // Visible width and scroll offset, for the ruler and the clips.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const update = () => setViewport({ width: el.clientWidth, scrollLeft: el.scrollLeft });
    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    el.addEventListener('scroll', update, { passive: true });
    return () => {
      observer.disconnect();
      el.removeEventListener('scroll', update);
    };
  }, []);

  const layout = useMemo(() => layoutTimeline(subtitles, trackCount), [subtitles, trackCount]);
  // Looked up on every render: the cue may have changed under the pointer.
  const hoveredSub = layout.clips.find((c) => c.id === hoveredId);
  // Auto height fits the rows; a user height stretches or shrinks them.
  const fixed = RULER_HEIGHT + SCROLLBAR_PAD;
  const minArea = fixed + layout.laneCount * MIN_ROW_HEIGHT;
  const areaHeight = storedHeight === null
    ? fixed + layout.laneCount * ROW_HEIGHT
    : Math.min(Math.max(storedHeight, minArea), Math.max(MAX_AREA_HEIGHT, minArea));
  const rowHeight = Math.min(MAX_ROW_HEIGHT, (areaHeight - fixed) / layout.laneCount);

  const contentWidth = viewport.width * zoomLevel;
  const pxPerSecond = contentWidth / duration;
  const framePx = pxPerSecond / fps;
  const showFrames = framePx >= MIN_FRAME_TICK_PX;
  const draggedCue = draggedEdge && subtitles.find((s) => s.id === draggedEdge.id);
  const dragged = draggedCue ? draggedCue[draggedEdge.edge] : null;

  // Ruler ticks for the visible range only (long videos at high zoom have thousands).
  const ticks = useMemo(() => {
    if (pxPerSecond <= 0) return [];
    const { major, minor } = rulerStep(pxPerSecond, 72, fps);
    const from = Math.max(0, Math.floor(viewport.scrollLeft / pxPerSecond / minor) * minor);
    const to = Math.min(duration, (viewport.scrollLeft + viewport.width) / pxPerSecond + minor);
    const result: { time: number; major: boolean }[] = [];
    for (let i = Math.round(from / minor); i * minor <= to; i++) {
      const time = i * minor;
      result.push({ time, major: Math.abs(time / major - Math.round(time / major)) < 1e-6 });
    }
    return result;
  }, [pxPerSecond, viewport, duration, fps]);

  useGlobalKeydown((e) => {
    if (!editable) return;
    const plain = !e.ctrlKey && !e.metaKey && !e.altKey;
    if (plain && isLetterKey(e, 's')) {
      e.preventDefault();
      setIsSnapping((prev) => !prev);
      return;
    }
    // Several tracks can be on screen: hotkeys edit the selected one.
    const store = useProcessingStore.getState();
    const cue = subtitleAt(store.subtitles, currentTime, activeTrack);
    if (!cue) return;

    let patch: { start?: number; end?: number } | null = null;
    if (plain && isLetterKey(e, 'i')) patch = { start: Math.min(currentTime, cue.end - MIN_CUE_SECONDS) };
    else if (plain && isLetterKey(e, 'o')) patch = { end: Math.max(currentTime, cue.start + MIN_CUE_SECONDS) };
    else if (e.altKey && e.code === 'BracketLeft') patch = { start: Math.max(0, cue.start - 1 / fps) };
    else if (e.altKey && e.code === 'BracketRight') patch = { start: Math.min(cue.end - MIN_CUE_SECONDS, cue.start + 1 / fps) };
    else if (e.ctrlKey && e.code === 'BracketLeft') patch = { end: Math.max(cue.start + MIN_CUE_SECONDS, cue.end - 1 / fps) };
    else if (e.ctrlKey && e.code === 'BracketRight') patch = { end: cue.end + 1 / fps };
    if (!patch) return;
    e.preventDefault();
    store.saveHistory();
    store.updateSubtitle(cue.id, patch);
  });

  const frameAt = (clientX: number) => {
    const rect = contentRef.current!.getBoundingClientRect();
    return Math.max(0, Math.min(totalFrames - 1, Math.floor(((clientX - rect.left) / rect.width) * totalFrames)));
  };

  const trackAt = (e: React.MouseEvent): number | null => {
    const clip = (e.target as HTMLElement).closest<HTMLElement>('[data-clip]');
    if (clip) {
      const cue = subtitles.find((s) => s.id === Number(clip.dataset.clip));
      return cue ? trackOf(cue) : null;
    }
    const lane = Math.floor((e.clientY - contentRef.current!.getBoundingClientRect().top - RULER_HEIGHT) / rowHeight);
    return layout.rows.find((r) => lane >= r.firstLane && lane < r.firstLane + r.lanes)?.track ?? null;
  };

  // Press to jump, keep moving to scrub.
  const handleMouseDown = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    // preventDefault keeps the focus, so let go of a text field explicitly.
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    const track = trackAt(e);
    if (track !== null) setActiveTrack(track);
    setCurrentFrame(frameAt(e.clientX));
    const onMove = (ev: MouseEvent) => setCurrentFrame(frameAt(ev.clientX));
    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const handleDoubleClick = (e: React.MouseEvent) => {
    if (!editable || (e.target as HTMLElement).closest('[data-clip]')) return;
    const track = trackAt(e);
    if (track !== null) addCue(track, frameAt(e.clientX));
  };

  // Anchor the tooltip just above the hovered clip (x follows the mouse),
  // so it never covers the clip and stays inside the timeline horizontally.
  const updateHoverAnchor = (clientX: number, clip?: HTMLElement) => {
    const rect = rootRef.current?.getBoundingClientRect();
    if (!rect) return;
    const x = Math.min(Math.max(clientX - rect.left, 130), rect.width - 130);
    setHoverAnchor((prev) => ({ x, y: clip ? clip.getBoundingClientRect().top - rect.top : prev.y }));
  };

  return (
    // The outer box has no overflow clip, so the tooltip can sit above the timeline.
    <div ref={rootRef} className="relative shrink-0">
      <ResizeHandle
        orientation="horizontal"
        className="absolute -top-[11px] inset-x-0 z-20 h-3 opacity-0 hover:opacity-100 focus-visible:opacity-100"
        label={t('layout.resizeTimeline')}
        onResizeStart={() => { resizeBase.current = areaHeight; }}
        // Dragging up makes the timeline taller.
        onResize={(delta) => setTimelineHeight(Math.round(resizeBase.current - delta))}
        onReset={() => setTimelineHeight(null)}
      />
      <div className="border border-border-main rounded-lg bg-bg-panel overflow-hidden select-none">
        <TransportBar
          isPlaying={isPlaying}
          onPlayPause={onPlayPause}
          autoPause={autoPause}
          onAutoPauseChange={onAutoPauseChange}
          isSnapping={isSnapping}
          onSnappingChange={setIsSnapping}
          zoomLevel={zoomLevel}
          onZoom={(direction) => handleZoomButton(direction, currentTime / duration)}
        />

        <div className="relative flex bg-bg-main" style={{ height: areaHeight }}>
          <TrackGutter rows={layout.rows} rowHeight={rowHeight} rulerHeight={RULER_HEIGHT} />

          <div ref={scrollRef} className="flex-1 min-w-0 h-full overflow-x-auto overflow-y-hidden">
            <div
              ref={contentRef}
              className="h-full relative cursor-pointer"
              style={{ width: `${zoomLevel * 100}%` }}
              onMouseDown={handleMouseDown}
              onDoubleClick={handleDoubleClick}
              onMouseMove={(e) => hoveredSub && updateHoverAnchor(e.clientX)}
              onMouseLeave={() => setHoveredId(null)}
            >
              <div className="absolute top-0 inset-x-0 border-b border-border-main" style={{ height: RULER_HEIGHT }}>
                {ticks.map(({ time, major }) => (
                  <div key={time} className="absolute bottom-0" style={{ left: `${(time / duration) * 100}%` }}>
                    <div className={cn('w-px bg-border-strong', major ? 'h-5' : 'h-1.5')} />
                    {major && (
                      <span className="absolute bottom-1 left-1.5 text-xs leading-none font-mono text-txt-muted whitespace-nowrap">
                        {showFrames ? formatTimeDisplay(time) : formatRulerTime(time)}
                      </span>
                    )}
                  </div>
                ))}
              </div>

              {layout.rows.map(({ track, firstLane, lanes }) => (
                <div
                  key={track}
                  className={cn('absolute inset-x-0 border-b border-border-main', trackCount > 1 && track === activeTrack && 'bg-white/[0.035]')}
                  style={{ top: RULER_HEIGHT + firstLane * rowHeight, height: lanes * rowHeight }}
                />
              ))}

              <div className="absolute inset-x-0 bottom-0" style={{ top: RULER_HEIGHT }}>
                {contentWidth > 0 && layout.clips.map((sub) => (
                  <SubtitleClip
                    key={sub.id}
                    sub={sub}
                    isActive={currentTime >= sub.start && currentTime <= sub.end}
                    editable={editable}
                    draggedEdge={draggedEdge?.id === sub.id ? draggedEdge.edge : null}
                    exactDuration={duration}
                    contentWidth={contentWidth}
                    rowHeight={rowHeight}
                    onMouseDownEdge={(e, cue, edge) => {
                      setActiveTrack(trackOf(cue));
                      handleEdgeMouseDown(e, cue, edge);
                    }}
                    onMouseEnter={(el) => {
                      const r = el.getBoundingClientRect();
                      updateHoverAnchor(r.left + r.width / 2, el);
                      setHoveredId(sub.id);
                    }}
                    onMouseLeave={() => setHoveredId((cur) => (cur === sub.id ? null : cur))}
                  />
                ))}
              </div>

              {/* Exact position of the edge being dragged. */}
              {dragged !== null && (
                <div className="absolute inset-y-0 z-20 w-px bg-brand-500 pointer-events-none" style={{ left: `${(dragged / duration) * 100}%` }}>
                  <span className={cn(
                    'absolute top-0 px-1.5 py-0.5 rounded bg-brand-500 text-brand-ink font-mono text-xs font-semibold whitespace-nowrap',
                    dragged > duration / 2 ? 'right-0' : 'left-0',
                  )}>
                    {formatTimeDisplay(dragged)} · {t('timeline.frame', { n: Math.round(dragged * fps) })}
                  </span>
                </div>
              )}

              <div ref={playheadRef} className="absolute inset-y-0 z-10 w-0.5 -ml-px bg-white pointer-events-none">
                {/* The current frame has a width once frames can be told apart. */}
                {showFrames && <div className="absolute inset-y-0 left-0 bg-white/15" style={{ width: framePx }} />}
                <div className="absolute top-0 -left-[5px] border-[6px] border-transparent border-t-white" />
              </div>
            </div>
          </div>

          {subtitles.length === 0 && (
            <p className="absolute left-40 right-0 grid place-items-center text-[13px] text-txt-muted pointer-events-none" style={{ top: RULER_HEIGHT, bottom: SCROLLBAR_PAD }}>
              {t('timeline.empty')}
            </p>
          )}
        </div>
      </div>

      {hoveredSub && !draggedEdge && (
        <div
          className="absolute z-50 w-64 p-2.5 rounded-lg border border-border-strong bg-bg-panel shadow-panel pointer-events-none"
          style={{ left: hoverAnchor.x, top: hoverAnchor.y, transform: 'translate(-50%, calc(-100% - 6px))' }}
        >
          <p className="mb-1 font-mono text-xs text-txt-muted">
            {formatTimeDisplay(hoveredSub.start)} → {formatTimeDisplay(hoveredSub.end)} · {t('timeline.seconds', { v: formatDuration(hoveredSub.end - hoveredSub.start) })}
          </p>
          <p className="text-[13px] line-clamp-3">{hoveredSub.text}</p>
        </div>
      )}
    </div>
  );
};
