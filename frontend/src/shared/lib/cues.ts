import type { SubtitleItem } from '../../types';

/**
 * Cues read less surely than this are offered for review. OCR already drops
 * everything below its own threshold (85% by default), so this sits above it.
 */
export const REVIEW_CONF = 0.93;

/** True until the user edits the cue or confirms its text. */
export const needsReview = (sub: SubtitleItem): boolean =>
  sub.conf < REVIEW_CONF && !sub.isEdited && !sub.verified;

/** First frame on which the cue is on screen. */
export const cueFrame = (sub: Pick<SubtitleItem, 'start'>, fps: number): number =>
  Math.max(0, Math.ceil(sub.start * fps - 1e-9));
