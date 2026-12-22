import type { SubtitleItem } from '../../../types';
import { trackOf } from '../../../shared/lib/tracks';

export interface ProcessedSubtitle extends SubtitleItem {
  /** Visual row on the timeline (not the subtitle track). */
  lane: number;
  /** Overlaps another cue of the same subtitle track. */
  hasOverlap?: boolean;
}

/** Block of rows that belongs to one subtitle track. */
export interface TrackRow {
  track: number;
  firstLane: number;
  lanes: number;
}

export interface TimelineLayout {
  clips: ProcessedSubtitle[];
  rows: TrackRow[];
  laneCount: number;
}

/**
 * Lays subtitles out in rows: each subtitle track gets its own block of rows
 * (an empty track still gets one), and overlapping cues within a track stack
 * into extra rows.
 */
export const layoutTimeline = (subtitles: SubtitleItem[], trackCount = 1): TimelineLayout => {
  const byTrack = new Map<number, SubtitleItem[]>();
  for (const sub of subtitles) {
    const track = trackOf(sub);
    byTrack.set(track, [...(byTrack.get(track) ?? []), sub]);
  }
  const totalTracks = Math.max(trackCount, ...[...byTrack.keys()].map((t) => t + 1), 1);

  const clips: ProcessedSubtitle[] = [];
  const rows: TrackRow[] = [];
  let laneOffset = 0;

  for (let track = 0; track < totalTracks; track++) {
    const sorted = [...(byTrack.get(track) ?? [])].sort((a, b) => a.start - b.start);
    const laneEnds: number[] = [];
    const group: ProcessedSubtitle[] = [];

    for (const sub of sorted) {
      let lane = 0;
      while (laneEnds[lane] > sub.start) lane++;
      laneEnds[lane] = sub.end;
      group.push({ ...sub, lane: laneOffset + lane });
    }

    for (let i = 0; i < group.length; i++) {
      for (let j = i + 1; j < group.length; j++) {
        if (group[j].start >= group[i].end) break;
        group[i].hasOverlap = true;
        group[j].hasOverlap = true;
      }
    }

    const lanes = Math.max(1, laneEnds.length);
    clips.push(...group);
    rows.push({ track, firstLane: laneOffset, lanes });
    laneOffset += lanes;
  }

  return { clips, rows, laneCount: laneOffset };
};

/** Width of one frame at the highest zoom. */
const MAX_FRAME_PX = 24;
/** Browsers cannot lay out elements much wider than this. */
const MAX_CONTENT_PX = 16_000_000;
/** From this width on, single frames are drawn on the ruler. */
export const MIN_FRAME_TICK_PX = 6;

/** Highest zoom: a frame is wide enough to hit with the mouse. */
export function maxZoom(totalFrames: number, viewportWidth: number): number {
  if (viewportWidth <= 0) return 1;
  return Math.max(1, Math.min(totalFrames * MAX_FRAME_PX, MAX_CONTENT_PX) / viewportWidth);
}

/**
 * Time of a dragged cue edge: the nearest snap target within reach, else the
 * nearest frame boundary. The reach is 4 frames, but never more than 8 px, so
 * snapping does not get in the way when zoomed in.
 */
export function dragTime(time: number, fps: number, pxPerSecond: number, targets: number[]): number {
  let reach = Math.min(4 / fps, 8 / pxPerSecond);
  let result = Math.round(time * fps) / fps;
  for (const target of targets) {
    const distance = Math.abs(time - target);
    if (distance < reach) {
      reach = distance;
      result = target;
    }
  }
  return result;
}

/** Ruler steps in seconds (labelled tick, minor tick), from fine to coarse. */
const RULER_STEPS: [number, number][] = [
  [0.1, 0.05], [0.2, 0.1], [0.5, 0.1],
  [1, 0.5], [2, 1], [5, 1], [10, 2], [15, 3], [30, 6],
  [60, 12], [120, 24], [300, 60], [600, 120], [1200, 240], [1800, 360], [3600, 720],
];

/**
 * Labelled tick spacing so labels stay at least `minPx` apart, plus the minor
 * tick spacing between them. Sub-second steps appear at high zoom, and with
 * `fps` given the minor ticks become single frames once they are wide enough.
 */
export function rulerStep(pxPerSecond: number, minPx = 72, fps = 0): { major: number; minor: number } {
  if (fps > 0 && pxPerSecond / fps >= MIN_FRAME_TICK_PX) {
    // Labels here carry hundredths and need more room.
    const frames = [5, 10, 20].find((n) => (n * pxPerSecond) / fps >= 100) ?? 20;
    return { major: frames / fps, minor: 1 / fps };
  }
  const [major, minor] = RULER_STEPS.find(([s]) => s * pxPerSecond >= minPx) ?? RULER_STEPS[RULER_STEPS.length - 1];
  return { major, minor };
}

/** Short ruler label: `m:ss`, `h:mm:ss` past an hour, tenths when the step is fractional. */
export function formatRulerTime(seconds: number): string {
  const tenths = Math.round(seconds * 10);
  const total = Math.floor(tenths / 10);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const ss = s.toString().padStart(2, '0') + (tenths % 10 ? `.${tenths % 10}` : '');
  return h > 0 ? `${h}:${m.toString().padStart(2, '0')}:${ss}` : `${m}:${ss}`;
}

/** Cue length for display: `0.8 s`, `2.4 s`, `12 s`. */
export function formatDuration(seconds: number): string {
  return seconds < 10 ? seconds.toFixed(1) : Math.round(seconds).toString();
}
