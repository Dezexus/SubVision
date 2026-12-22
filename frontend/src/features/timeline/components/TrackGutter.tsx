import { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { useVideoStore } from '../../../store/videoStore';
import { useProcessingStore } from '../../../store/processingStore';
import { setWorkspaceMode, useWorkspaceMode } from '../../../store/workspace';
import { cn, trackColor, trackOf } from '../../../shared/lib';
import { ConfirmDialog, IconButton } from '../../../shared/ui';
import { useTranslation } from '../../../i18n';
import { useTrackLabel } from '../../../hooks/useTrackLabel';
import type { TrackRow } from '../utils/timelineUtils';

interface Props {
  rows: TrackRow[];
  rowHeight: number;
  rulerHeight: number;
}

/**
 * Track names at the left of the timeline: the one place to pick, rename and
 * remove tracks. The frame, the list and the settings follow the current one.
 */
export const TrackGutter = ({ rows, rowHeight, rulerHeight }: Props) => {
  const { t } = useTranslation();
  const label = useTrackLabel();
  const mode = useWorkspaceMode();
  const activeTrack = useVideoStore((s) => s.activeTrack);
  const setActiveTrack = useVideoStore((s) => s.setActiveTrack);
  const renameTrack = useVideoStore((s) => s.renameTrack);
  const removeTrack = useVideoStore((s) => s.removeTrack);
  const subtitles = useProcessingStore((s) => s.subtitles);
  const isProcessing = useProcessingStore((s) => s.isProcessing);

  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState('');
  const [removing, setRemoving] = useState<number | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const current = Math.min(activeTrack, rows.length - 1);
  const cueCount = (track: number) => subtitles.filter((s) => trackOf(s) === track).length;

  useEffect(() => {
    if (editing !== null) inputRef.current?.select();
  }, [editing]);

  const startRename = (track: number) => {
    setDraft(label(track));
    setEditing(track);
  };

  const commitRename = () => {
    // The untouched default name stays a default, so it follows the interface language.
    if (editing !== null && draft.trim() !== label(editing)) renameTrack(editing, draft);
    setEditing(null);
  };

  const remove = (track: number) => {
    removeTrack(track);
    setRemoving(null);
    if (mode !== 'ocr' && useProcessingStore.getState().subtitles.length === 0) setWorkspaceMode('ocr');
  };

  return (
    <div className="shrink-0 w-40 border-r border-border-main bg-bg-panel">
      <div className="border-b border-border-main" style={{ height: rulerHeight }} />
      {rows.map(({ track, lanes }) => {
        const count = cueCount(track);
        const isCurrent = track === current;
        return (
          <div
            key={track}
            className={cn('relative flex items-center pr-1 border-b border-border-main', isCurrent && rows.length > 1 && 'bg-bg-hover')}
            style={{ height: lanes * rowHeight }}
          >
            {isCurrent && rows.length > 1 && <span className={cn('absolute inset-y-0 left-0 w-[3px]', trackColor(track).bg)} />}
            {editing === track ? (
              <input
                ref={inputRef}
                value={draft}
                maxLength={40}
                aria-label={t('tracks.rename')}
                onChange={(e) => setDraft(e.target.value)}
                onBlur={commitRename}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') commitRename();
                  if (e.key === 'Escape') setEditing(null);
                }}
                className="flex-1 min-w-0 h-8 ml-2 px-1.5 rounded-md border border-brand-500 bg-bg-main text-[13px]"
              />
            ) : (
              <button
                type="button"
                aria-pressed={isCurrent}
                title={`${label(track)} · ${t('tracks.renameHint')}`}
                onClick={() => setActiveTrack(track)}
                onDoubleClick={() => startRename(track)}
                onKeyDown={(e) => {
                  if (e.key !== 'F2') return;
                  e.preventDefault();
                  startRename(track);
                }}
                className={cn(
                  'flex-1 min-w-0 h-full flex items-center gap-2 px-3 text-left text-[13px] font-semibold',
                  isCurrent ? 'text-txt-main' : 'text-txt-muted hover:text-txt-main',
                )}
              >
                <span className={cn('w-2 h-2 rounded-full shrink-0', trackColor(track).bg)} />
                <span className="truncate">{label(track)}</span>
                {count > 0 && <span className="ml-auto font-mono text-xs font-normal text-txt-muted">{count}</span>}
              </button>
            )}
            {rows.length > 1 && !isProcessing && editing !== track && (
              <IconButton
                label={`${t('tracks.remove')}: ${label(track)}`}
                tone="danger"
                className="w-7 h-7"
                onClick={() => (count > 0 ? setRemoving(track) : remove(track))}
              >
                <X size={14} />
              </IconButton>
            )}
          </div>
        );
      })}
      <ConfirmDialog
        open={removing !== null}
        title={t('tracks.removeTitle', { name: removing === null ? '' : label(removing) })}
        description={t('tracks.removeText', { count: removing === null ? 0 : cueCount(removing) })}
        confirmLabel={t('tracks.remove')}
        cancelLabel={t('common.cancel')}
        onConfirm={() => removing !== null && remove(removing)}
        onCancel={() => setRemoving(null)}
      />
    </div>
  );
};
