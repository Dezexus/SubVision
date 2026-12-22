import { memo, useEffect, useRef } from 'react';
import { Check, ListEnd, Trash2 } from 'lucide-react';
import type { SubtitleItem } from '../../../types';
import { useProcessingStore } from '../../../store/processingStore';
import { useUIStore } from '../../../store/uiStore';
import { useVideoStore } from '../../../store/videoStore';
import { cn, cueFrame, formatTimeDisplay, needsReview, trackOf } from '../../../shared/lib';
import { IconButton } from '../../../shared/ui';
import { useTranslation } from '../../../i18n';

interface Props {
  item: SubtitleItem;
  isActive: boolean;
  /** Another cue follows in the same track, so Merge is possible. */
  hasNext: boolean;
  onFocusChange: (id: number | null) => void;
  onConfirm: (item: SubtitleItem) => void;
}

/** One cue of the list. Memoized: re-renders only when its own item or active state changes. */
export const SubtitleCard = memo(({ item, isActive, hasNext, onFocusChange, onConfirm }: Props) => {
  const { t } = useTranslation();
  const updateSubtitle = useProcessingStore((s) => s.updateSubtitle);
  const deleteSubtitle = useProcessingStore((s) => s.deleteSubtitle);
  const mergeSubtitles = useProcessingStore((s) => s.mergeSubtitles);
  const beginEdit = useProcessingStore((s) => s.beginEdit);
  const endEdit = useProcessingStore((s) => s.endEdit);
  const wantsFocus = useUIStore((s) => s.focusCueId === item.id);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const review = needsReview(item);

  useEffect(() => {
    if (!wantsFocus) return;
    textRef.current?.focus();
    useUIStore.getState().setFocusCueId(null);
  }, [wantsFocus]);

  const jump = () => {
    const { metadata, setCurrentFrame } = useVideoStore.getState();
    if (metadata) setCurrentFrame(cueFrame(item, metadata.fps));
  };

  return (
    <div className={cn('px-2 pt-1 pb-2.5 rounded-lg border', isActive ? 'border-brand-500 bg-brand-500/15' : 'border-transparent')}>
      <div className="flex items-center gap-1.5 min-h-8">
        <button
          type="button"
          onClick={jump}
          title={t('subtitles.jump')}
          className="px-1 rounded font-mono text-[13px] text-txt-muted hover:text-brand-500 whitespace-nowrap"
        >
          {formatTimeDisplay(item.start)} → {formatTimeDisplay(item.end)}
        </button>
        {review && (
          <span title={t('subtitles.confidence')} className="px-2 rounded-full border border-dashed border-warn text-xs font-semibold text-warn">
            {Math.round(item.conf * 100)}%
          </span>
        )}
        <span className="ml-auto flex">
          {review && <IconButton label={t('subtitles.confirm')} onClick={() => onConfirm(item)}><Check size={17} /></IconButton>}
          <IconButton label={t('subtitles.merge')} disabled={!hasNext} onClick={() => mergeSubtitles(item.id)}><ListEnd size={16} /></IconButton>
          <IconButton label={t('subtitles.delete')} tone="danger" onClick={() => deleteSubtitle(item.id)}><Trash2 size={16} /></IconButton>
        </span>
      </div>
      <textarea
        ref={textRef}
        value={item.text}
        rows={item.text.split('\n').length}
        spellCheck={false}
        aria-label={t('subtitles.text')}
        placeholder={t('subtitles.text')}
        onFocus={() => {
          beginEdit();
          onFocusChange(item.id);
          useVideoStore.getState().setActiveTrack(trackOf(item));
          if (!isActive) jump();
        }}
        onBlur={() => {
          endEdit();
          onFocusChange(null);
        }}
        onChange={(e) => updateSubtitle(item.id, { text: e.target.value })}
        className="block w-full px-2.5 py-2 resize-none [field-sizing:content] rounded-md border border-border-main bg-bg-main leading-snug focus:border-brand-500 focus:outline-none"
      />
    </div>
  );
});

SubtitleCard.displayName = 'SubtitleCard';
