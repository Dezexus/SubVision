import { Fragment, useMemo } from 'react';
import { useShallow } from 'zustand/react/shallow';
import { useVideoStore } from '../../../store/videoStore';
import { useProcessingStore } from '../../../store/processingStore';
import { settingsForTrack, useBlurStore } from '../../../store/blurStore';
import { calculateTextRect, DEFAULT_FIT_PADDING, effectRect, isFitted, PLACEHOLDER_TEXT, settingsFromRect, type TextRect } from '../../../shared/lib/textGeometry';
import { cn, countTracks, trackColor, trackOf } from '../../../shared/lib';
import { useTranslation } from '../../../i18n';
import { useTrackLabel } from '../../../hooks/useTrackLabel';
import type { SubtitleItem, VideoMetadata } from '../../../types';

type Handle = 'move' | 'nw' | 'ne' | 'sw' | 'se';

const HANDLES: { handle: Exclude<Handle, 'move'>; className: string }[] = [
  { handle: 'nw', className: '-left-2 -top-2 cursor-nwse-resize' },
  { handle: 'ne', className: '-right-2 -top-2 cursor-nesw-resize' },
  { handle: 'sw', className: '-left-2 -bottom-2 cursor-nesw-resize' },
  { handle: 'se', className: '-right-2 -bottom-2 cursor-nwse-resize' },
];

const MIN_SIZE = 12;
const MAX_FIT_PADDING = 60;
const clamp = (v: number, min: number, max: number) => Math.max(min, Math.min(max, v));

/** New rectangle after dragging `handle` by (dx, dy) video pixels; stays inside the frame. */
function dragRect(from: TextRect, handle: Handle, dx: number, dy: number, frameW: number, frameH: number): TextRect {
  if (handle === 'move') {
    return { ...from, x: clamp(from.x + dx, 0, frameW - from.w), y: clamp(from.y + dy, 0, frameH - from.h) };
  }
  let left = from.x;
  let right = from.x + from.w;
  let top = from.y;
  let bottom = from.y + from.h;
  if (handle.includes('w')) left = clamp(left + dx, 0, right - MIN_SIZE);
  if (handle.includes('e')) right = clamp(right + dx, left + MIN_SIZE, frameW);
  if (handle.includes('n')) top = clamp(top + dy, 0, bottom - MIN_SIZE);
  if (handle.includes('s')) bottom = clamp(bottom + dy, top + MIN_SIZE, frameH);
  return { x: left, y: top, w: right - left, h: bottom - top };
}

/** The cue nearest in time whose place on the frame is known. */
function nearestBoxed(cues: SubtitleItem[], time: number): SubtitleItem | undefined {
  const distance = (s: SubtitleItem) => Math.max(s.start - time, time - s.end, 0);
  return cues.filter((s) => s.box && s.text.trim()).reduce<SubtitleItem | undefined>(
    (best, s) => (!best || distance(s) < distance(best) ? s : best), undefined);
}

/** The rectangle as CSS, in percent of the frame. */
const place = (rect: TextRect, frameW: number, frameH: number) => ({
  left: `${(rect.x / frameW) * 100}%`,
  top: `${(rect.y / frameH) * 100}%`,
  width: `${(rect.w / frameW) * 100}%`,
  height: `${(rect.h / frameH) * 100}%`,
});

/** Mask that is solid over the zone and fades to the edges of the effect around it, like the render. */
function fadeMask(zone: TextRect, effect: TextRect): React.CSSProperties {
  const fade = (side: string, before: number, size: number, total: number) =>
    `linear-gradient(${side}, ${before > 0 ? 'transparent' : '#000'}, #000 ${(before / total) * 100}%, #000 ${((before + size) / total) * 100}%, ${before + size < total ? 'transparent' : '#000'})`;
  return {
    maskImage: [
      fade('to right', zone.x - effect.x, zone.w, effect.w),
      fade('to bottom', zone.y - effect.y, zone.h, effect.h),
    ].join(', '),
    maskComposite: 'intersect',
  };
}

interface Props {
  metadata: VideoMetadata;
  showFrames: boolean;
  isPlaying: boolean;
  /** Blur the picture under the zones with CSS: during playback and until the exact preview arrives. */
  liveBlur: boolean;
}

/**
 * Removal zones on the frame. Every track is shown, since the render removes
 * all of them: the cue on screen, or a dashed box of typical size.
 */
export const ZoneOverlay = ({ metadata, showFrames, isPlaying, liveBlur }: Props) => {
  const { t } = useTranslation();
  const label = useTrackLabel();
  const currentFrameIndex = useVideoStore((s) => s.currentFrameIndex);
  const regionCount = useVideoStore((s) => s.rois.length);
  const activeTrack = useVideoStore((s) => s.activeTrack);
  const setActiveTrack = useVideoStore((s) => s.setActiveTrack);
  const subtitles = useProcessingStore((s) => s.subtitles);
  const isProcessing = useProcessingStore((s) => s.isProcessing);
  const setTrackSettings = useBlurStore((s) => s.setTrackSettings);
  const setPositioned = useBlurStore((s) => s.setPositioned);
  const blurState = useBlurStore(useShallow((s) => ({
    trackSettings: s.trackSettings, defaultBlurSettings: s.defaultBlurSettings, shared: s.shared,
  })));

  const { width, height, fps } = metadata;
  const trackCount = countTracks(regionCount, subtitles);

  const zones = useMemo(() => {
    const time = currentFrameIndex / fps;
    return Array.from({ length: trackCount }, (_, track) => {
      const cue = subtitles.find((s) => trackOf(s) === track && time >= s.start && time <= s.end && s.text.trim());
      const settings = settingsForTrack(blurState, track);
      // Between cues a fitted zone shows where the nearest one was.
      const shown = cue ?? (settings.fit_text !== false ? nearestBoxed(subtitles.filter((s) => trackOf(s) === track), time) : undefined);
      const text = shown?.text.trim() ?? PLACEHOLDER_TEXT;
      const rect = calculateTextRect(text, width, height, settings, shown?.box);
      return { track, text, settings, idle: !cue, fitted: isFitted(settings, shown?.box), rect, effect: effectRect(rect, width, height, settings) };
    });
  }, [subtitles, currentFrameIndex, fps, trackCount, blurState, width, height]);

  const startDrag = (e: React.PointerEvent<HTMLElement>, zone: (typeof zones)[number], handle: Handle) => {
    if (isProcessing || e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const frame = e.currentTarget.closest('[data-zones]')!.getBoundingClientRect();
    const start = { x: e.clientX, y: e.clientY };
    setActiveTrack(zone.track);
    // The place of a fitted zone is measured; only its margin is a matter of taste.
    if (zone.fitted && handle === 'move') return;
    const padding = zone.settings.fit_padding ?? DEFAULT_FIT_PADDING;

    const onMove = (ev: PointerEvent) => {
      let dx = Math.round((ev.clientX - start.x) * (width / frame.width));
      let dy = Math.round((ev.clientY - start.y) * (height / frame.height));
      // Shift keeps a move on the dominant axis.
      if (ev.shiftKey && handle === 'move') {
        if (Math.abs(dx) > Math.abs(dy)) dy = 0;
        else dx = 0;
      }
      if (zone.fitted) {
        const outX = handle.includes('w') ? -dx : dx;
        const outY = handle.includes('n') ? -dy : dy;
        const grow = Math.abs(outX) > Math.abs(outY) ? outX : outY;
        setTrackSettings(zone.track, { fit_padding: clamp(padding + grow, 0, MAX_FIT_PADDING) });
        return;
      }
      const next = settingsFromRect(zone.text, width, dragRect(zone.rect, handle, dx, dy, width, height), zone.settings);
      setPositioned(zone.track, true);
      setTrackSettings(zone.track, handle === 'move' ? { y: next.y, x_offset: next.x_offset } : next);
    };
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
  };

  return (
    <div data-zones className="absolute inset-0 z-10 pointer-events-none">
      {zones.map((zone) => {
        const { track, rect, effect, settings, idle, fitted } = zone;
        const isCurrent = track === activeTrack;
        const blurred = liveBlur && !idle && settings.mode === 'blur';
        // Playback shows the result, so a zone that is being blurred loses its frame.
        const framed = showFrames && !(isPlaying && settings.mode === 'blur');
        return (
          <Fragment key={track}>
            {blurred && (
              <div
                className="absolute"
                style={{
                  ...place(effect, width, height),
                  ...fadeMask(rect, effect),
                  backdropFilter: `blur(${(settings.sigma / width) * 100}cqw)`,
                }}
              />
            )}
            {framed && isCurrent && (
              <div
                className={cn('absolute border border-dotted rounded opacity-70', trackColor(track).border)}
                style={place(effect, width, height)}
              />
            )}
            <div
              title={framed ? t(fitted ? 'editor.fittedZone' : 'editor.dragZone') : undefined}
              onPointerDown={(e) => framed && startDrag(e, zone, 'move')}
              className={cn(
                'absolute touch-none',
                framed && 'pointer-events-auto border-2',
                framed && !fitted && 'cursor-move',
                framed && trackColor(track).border,
                framed && (idle || !isCurrent) && 'border-dashed',
                isCurrent && 'z-10',
              )}
              style={place(rect, width, height)}
            >
              {framed && (
                <span className={cn('absolute bottom-full -left-0.5 px-2 py-0.5 rounded-t text-xs font-semibold text-brand-ink whitespace-nowrap', trackColor(track).bg)}>
                  {trackCount > 1 ? label(track) : t('editor.zone')}
                </span>
              )}
              {framed && isCurrent && !isProcessing && HANDLES.map(({ handle, className }) => (
                <i
                  key={handle}
                  onPointerDown={(e) => startDrag(e, zone, handle)}
                  className={cn('absolute w-3.5 h-3.5 bg-white border-2 rounded-[3px]', trackColor(track).border, className)}
                />
              ))}
            </div>
          </Fragment>
        );
      })}
    </div>
  );
};
