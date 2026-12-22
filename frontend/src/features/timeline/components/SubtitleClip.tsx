import React from 'react';
import { cn, needsReview } from '../../../shared/lib';
import type { ProcessedSubtitle } from '../utils/timelineUtils';

/** Default row height; the timeline scales rows when the user resizes it. */
export const ROW_HEIGHT = 46;
/** Show the cue text once the clip is at least this wide. */
const MIN_TEXT_WIDTH_PX = 32;
/** Space left between neighbouring cues so each block reads at its own length. */
const GAP_PX = 1;
/** Very short cues stay visible (and grabbable) at this width. */
const MIN_CLIP_PX = 3;

interface Props {
  sub: ProcessedSubtitle;
  isActive: boolean;
  /** Edges can be dragged. */
  editable: boolean;
  draggedEdge: 'start' | 'end' | null;
  exactDuration: number;
  /** Width of the whole scrollable timeline in px (viewport × zoom). */
  contentWidth: number;
  rowHeight: number;
  onMouseDownEdge: (e: React.MouseEvent, sub: ProcessedSubtitle, edge: 'start' | 'end') => void;
  /** Receives the clip element so the tooltip can anchor above it. */
  onMouseEnter: (el: HTMLElement) => void;
  onMouseLeave: () => void;
}

/** One cue on the timeline. Only doubtful cues get a color, so they stand out. */
export const SubtitleClip = ({
  sub, isActive, editable, draggedEdge, exactDuration, contentWidth, rowHeight, onMouseDownEdge, onMouseEnter, onMouseLeave,
}: Props) => {
  // Whole pixels from the exact times: the left edge is where the cue starts,
  // the width is its real length minus a 1px gap to the next cue.
  const left = Math.round((sub.start / exactDuration) * contentWidth);
  const right = Math.round((sub.end / exactDuration) * contentWidth);
  const width = Math.max(MIN_CLIP_PX, right - left - GAP_PX);
  const height = Math.round(rowHeight * 0.78);

  return (
    <div
      data-clip={sub.id}
      style={{ left, width, height, top: sub.lane * rowHeight + (rowHeight - height) / 2 }}
      onMouseEnter={(e) => onMouseEnter(e.currentTarget)}
      onMouseLeave={onMouseLeave}
      className={cn(
        'absolute flex items-center overflow-clip rounded-[5px] border text-xs border-border-strong bg-bg-surface',
        needsReview(sub) && 'border-dashed border-warn bg-warn/15',
        isActive && 'border-brand-500 bg-brand-500/20',
        sub.hasOverlap && 'outline-1 outline-danger',
      )}
    >
      {width >= MIN_TEXT_WIDTH_PX && <span className="sticky left-0 px-1.5 whitespace-nowrap">{sub.text}</span>}
      {editable && (['start', 'end'] as const).map((edge) => (
        <span
          key={edge}
          onMouseDown={(e) => onMouseDownEdge(e, sub, edge)}
          className={cn(
            'absolute inset-y-0 w-1.5 cursor-col-resize hover:bg-brand-500',
            edge === 'start' ? 'left-0' : 'right-0',
            draggedEdge === edge && 'bg-brand-500',
          )}
        />
      ))}
    </div>
  );
};
