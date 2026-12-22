import { describe, expect, it } from 'vitest';
import { cueFrame, needsReview, REVIEW_CONF } from './cues';

const cue = { id: 1, start: 1, end: 2, text: 'a', conf: REVIEW_CONF - 0.01 };

describe('needsReview', () => {
  it('flags a cue read below the threshold', () => {
    expect(needsReview(cue)).toBe(true);
    expect(needsReview({ ...cue, conf: REVIEW_CONF })).toBe(false);
  });

  it('is settled by an edit or a confirmation', () => {
    expect(needsReview({ ...cue, isEdited: true })).toBe(false);
    expect(needsReview({ ...cue, verified: true })).toBe(false);
  });
});

describe('cueFrame', () => {
  it('lands on a frame inside the cue', () => {
    expect(cueFrame({ start: 1 }, 25)).toBe(25);
    expect(cueFrame({ start: 1.01 }, 25)).toBe(26);
    for (let frame = 0; frame < 500; frame++) expect(cueFrame({ start: frame / 23.976 }, 23.976)).toBe(frame);
  });
});
