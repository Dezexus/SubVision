import { useRef, useEffect, useState, useCallback, useMemo } from 'react';
import { useVirtualizer } from '@tanstack/react-virtual';
import { LocateFixed } from 'lucide-react';
import { useProcessingStore } from '../../../store/processingStore';
import { useVideoStore } from '../../../store/videoStore';
import { useUIStore } from '../../../store/uiStore';
import { cn, countTracks, cueFrame, needsReview, trackOf } from '../../../shared/lib';
import { Button, LinkButton } from '../../../shared/ui';
import { useTrackLabel } from '../../../hooks/useTrackLabel';
import { useTranslation } from '../../../i18n';
import type { SubtitleItem } from '../../../types';
import { SubtitleCard } from './SubtitleCard';

/** Virtualized cues of the current track; scrolls along with the video. */
export const SubtitleList = () => {
  const { t } = useTranslation();
  const label = useTrackLabel();
  const allSubtitles = useProcessingStore((s) => s.subtitles);
  const confirmSubtitle = useProcessingStore((s) => s.confirmSubtitle);
  const regionCount = useVideoStore((s) => s.rois.length);
  const activeTrack = useVideoStore((s) => s.activeTrack);
  const setActiveTrack = useVideoStore((s) => s.setActiveTrack);
  const currentFrameIndex = useVideoStore((s) => s.currentFrameIndex);
  const setCurrentFrame = useVideoStore((s) => s.setCurrentFrame);
  const fps = useVideoStore((s) => s.metadata?.fps ?? 25);
  const filter = useUIStore((s) => s.cueFilter);
  const setFilter = useUIStore((s) => s.setCueFilter);
  const focusCueId = useUIStore((s) => s.focusCueId);

  const track = Math.min(activeTrack, countTracks(regionCount, allSubtitles) - 1);
  // The cue being typed in stays in the "check" list although editing settles it.
  const [focusedId, setFocusedId] = useState<number | null>(null);

  const own = useMemo(() => allSubtitles.filter((s) => trackOf(s) === track), [allSubtitles, track]);
  const doubtful = useMemo(() => own.filter(needsReview), [own]);
  const subtitles = useMemo(
    () => (filter === 'all' ? own : own.filter((s) => needsReview(s) || s.id === focusedId)),
    [own, filter, focusedId],
  );
  const lastId = own.at(-1)?.id;
  const otherDoubtful = useMemo(
    () => allSubtitles.find((s) => trackOf(s) !== track && needsReview(s)),
    [allSubtitles, track],
  );

  const parentRef = useRef<HTMLDivElement>(null);
  const [follow, setFollow] = useState(true);

  const time = currentFrameIndex / fps;
  const activeIndex = subtitles.findIndex((s) => time >= s.start && time <= s.end);

  // TanStack Virtual intentionally returns functions that React Compiler cannot memoize.
  // eslint-disable-next-line react-hooks/incompatible-library
  const rowVirtualizer = useVirtualizer({
    count: subtitles.length,
    getScrollElement: () => parentRef.current,
    getItemKey: (index) => subtitles[index].id,
    estimateSize: () => 94,
    overscan: 8,
  });

  useEffect(() => {
    if (follow && activeIndex >= 0) rowVirtualizer.scrollToIndex(activeIndex, { align: 'auto' });
  }, [activeIndex, follow, rowVirtualizer]);

  // A new cue: bring its card into view, the card then takes the focus.
  const focusIndex = focusCueId === null ? -1 : subtitles.findIndex((s) => s.id === focusCueId);
  useEffect(() => {
    if (focusIndex >= 0) rowVirtualizer.scrollToIndex(focusIndex, { align: 'auto' });
  }, [focusIndex, rowVirtualizer]);

  const stopFollowing = useCallback(() => setFollow(false), []);

  // Confirming moves on to the next doubtful cue, so checking is a run of single clicks.
  const handleConfirm = useCallback((item: SubtitleItem) => {
    confirmSubtitle(item.id);
    const left = useProcessingStore.getState().subtitles.filter((s) => trackOf(s) === trackOf(item) && needsReview(s));
    const next = left.find((s) => s.start > item.start) ?? left[0];
    if (!next) return;
    setFollow(true);
    setCurrentFrame(cueFrame(next, fps));
  }, [confirmSubtitle, setCurrentFrame, fps]);

  const chip = (value: typeof filter, text: string, count: number, warn = false) => (
    <button
      type="button"
      aria-pressed={filter === value}
      onClick={() => setFilter(value)}
      className={cn(
        'min-h-[30px] px-3 rounded-full border text-[13px] font-semibold',
        filter === value ? 'border-txt-main bg-bg-surface text-txt-main' : 'border-border-strong text-txt-muted hover:text-txt-main',
      )}
    >
      {text} <span className={cn(warn && count > 0 && 'text-warn')}>{count}</span>
    </button>
  );

  return (
    <>
      <div className="shrink-0 flex gap-1.5 px-5 pt-1 pb-3">
        {chip('all', t('subtitles.filterAll'), own.length)}
        {chip('review', t('subtitles.filterReview'), doubtful.length, true)}
      </div>

      {subtitles.length === 0 ? (
        <div className="m-auto p-6 text-center text-txt-muted">
          <p>{filter === 'review' ? t('subtitles.allChecked') : t('subtitles.empty')}</p>
          {filter === 'review' && otherDoubtful && (
            <LinkButton className="mt-2" onClick={() => setActiveTrack(trackOf(otherDoubtful))}>
              {t('subtitles.checkOther', { name: label(trackOf(otherDoubtful)) })}
            </LinkButton>
          )}
        </div>
      ) : (
        <div className="relative flex-1 min-h-0">
          <div ref={parentRef} className="h-full overflow-y-auto px-3 pb-4" onWheel={stopFollowing} onTouchMove={stopFollowing}>
            <div className="w-full relative" style={{ height: rowVirtualizer.getTotalSize() }}>
              {rowVirtualizer.getVirtualItems().map((row) => {
                const sub = subtitles[row.index];
                return (
                  <div
                    key={sub.id}
                    data-index={row.index}
                    ref={rowVirtualizer.measureElement}
                    className="absolute top-0 left-0 w-full pb-0.5"
                    style={{ transform: `translateY(${row.start}px)` }}
                  >
                    <SubtitleCard
                      item={sub}
                      isActive={time >= sub.start && time <= sub.end}
                      hasNext={sub.id !== lastId}
                      onFocusChange={setFocusedId}
                      onConfirm={handleConfirm}
                    />
                  </div>
                );
              })}
            </div>
          </div>
          {!follow && (
            <Button
              variant="secondary"
              size="sm"
              icon={<LocateFixed size={15} />}
              className="absolute bottom-3 left-1/2 -translate-x-1/2 shadow-panel whitespace-nowrap"
              onClick={() => setFollow(true)}
            >
              {t('subtitles.follow')}
            </Button>
          )}
        </div>
      )}
    </>
  );
};
