import { useVideoStore } from '../../../store/videoStore';
import { useProcessingStore } from '../../../store/processingStore';
import { cn, countTracks, needsReview, trackColor, trackOf } from '../../../shared/lib';
import type { Roi, VideoMetadata } from '../../../types';

/** Where the captions go when a track has no region (an imported SRT). */
const fallbackRegion = ({ width, height }: VideoMetadata): Roi =>
  [width * 0.1, height * 0.8, width * 0.8, height * 0.2];

/**
 * Recognized text of the current moment next to the burned-in one, so the two
 * can be compared while the video plays. It sits on the inner side of the
 * track's region and never covers the original.
 */
export const CueOverlay = ({ metadata }: { metadata: VideoMetadata }) => {
  const rois = useVideoStore((s) => s.rois);
  const time = useVideoStore((s) => s.currentFrameIndex) / metadata.fps;
  const subtitles = useProcessingStore((s) => s.subtitles);

  return Array.from({ length: countTracks(rois.length, subtitles) }, (_, track) => {
    const cue = subtitles.find((s) => trackOf(s) === track && time >= s.start && time <= s.end);
    if (!cue?.text.trim()) return null;
    const roi = rois[track];
    const [x, y, w, h] = roi && roi[2] > 0 && roi[3] > 0 ? roi : fallbackRegion(metadata);
    const above = y + h / 2 > metadata.height / 2;
    return (
      <div
        key={track}
        className="absolute z-10 flex justify-center py-1.5 pointer-events-none"
        style={{
          left: `${(x / metadata.width) * 100}%`,
          width: `${(w / metadata.width) * 100}%`,
          ...(above
            ? { bottom: `${(1 - y / metadata.height) * 100}%` }
            : { top: `${((y + h) / metadata.height) * 100}%` }),
        }}
      >
        <p
          className={cn(
            'px-3 py-1 rounded-md border bg-bg-main/85 text-center font-semibold leading-snug whitespace-pre-line text-[clamp(14px,2.4cqw,30px)]',
            needsReview(cue) ? 'border-dashed border-warn' : trackColor(track).border,
          )}
        >
          {cue.text}
        </p>
      </div>
    );
  });
};
