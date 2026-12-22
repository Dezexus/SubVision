import { ChevronLeft, ChevronRight, Magnet, Pause, Play, Plus, TimerReset, Volume2, ZoomIn, ZoomOut } from 'lucide-react';
import { useVideoStore } from '../../../store/videoStore';
import { useProcessingStore } from '../../../store/processingStore';
import { useUIStore } from '../../../store/uiStore';
import { setWorkspaceMode, useWorkspaceMode } from '../../../store/workspace';
import { countTracks, formatTimeDisplay, MAX_TRACKS, needsReview } from '../../../shared/lib';
import { Button, IconButton } from '../../../shared/ui';
import { useTranslation } from '../../../i18n';

interface Props {
  isPlaying: boolean;
  onPlayPause: () => void;
  autoPause: boolean;
  onAutoPauseChange: (value: boolean) => void;
  isSnapping: boolean;
  onSnappingChange: (value: boolean) => void;
  zoomLevel: number;
  onZoom: (direction: number) => void;
}

/** Playback and timeline controls between the frame and the tracks. */
export const TransportBar = ({
  isPlaying, onPlayPause, autoPause, onAutoPauseChange, isSnapping, onSnappingChange, zoomLevel, onZoom,
}: Props) => {
  const { t } = useTranslation();
  const mode = useWorkspaceMode();
  const metadata = useVideoStore((s) => s.metadata);
  const frame = useVideoStore((s) => s.currentFrameIndex);
  const setCurrentFrame = useVideoStore((s) => s.setCurrentFrame);
  const volume = useVideoStore((s) => s.previewVolume);
  const setVolume = useVideoStore((s) => s.setPreviewVolume);
  const regionCount = useVideoStore((s) => s.rois.length);
  const addTrack = useVideoStore((s) => s.addTrack);
  const subtitles = useProcessingStore((s) => s.subtitles);
  const isProcessing = useProcessingStore((s) => s.isProcessing);
  const addToast = useUIStore((s) => s.addToast);

  if (!metadata) return null;

  const last = metadata.total_frames - 1;
  const trackCount = countTracks(regionCount, subtitles);

  const handleAddTrack = () => {
    addTrack();
    if (mode === 'ocr') return;
    // A track starts with its region, and regions are drawn on the recognition stage.
    setWorkspaceMode('ocr');
    addToast(t('tracks.addedElsewhere'));
  };

  return (
    <div className="flex items-center flex-wrap gap-x-1 gap-y-1 px-2.5 py-1.5 border-b border-border-main">
      <IconButton label={t('timeline.stepBack')} onClick={() => setCurrentFrame((f) => Math.max(0, f - 1))}>
        <ChevronLeft size={18} />
      </IconButton>
      <IconButton label={t('timeline.playPause')} className="w-9 h-9 bg-bg-surface text-txt-main" onClick={onPlayPause}>
        {isPlaying ? <Pause size={17} fill="currentColor" /> : <Play size={17} fill="currentColor" />}
      </IconButton>
      <IconButton label={t('timeline.stepForward')} onClick={() => setCurrentFrame((f) => Math.min(last, f + 1))}>
        <ChevronRight size={18} />
      </IconButton>
      <p className="ml-2 font-mono text-[13px] whitespace-nowrap">
        {formatTimeDisplay(frame / metadata.fps)}
        <span className="text-txt-muted"> / {formatTimeDisplay(metadata.total_frames / metadata.fps)} · {t('timeline.frame', { n: frame })}</span>
      </p>
      <label className="ml-3 flex items-center gap-1.5 text-txt-muted" title={t('timeline.volume')}>
        <Volume2 size={16} aria-hidden />
        <input
          type="range"
          min={0}
          max={1}
          step={0.01}
          value={volume}
          aria-label={t('timeline.volume')}
          onChange={(e) => setVolume(Number(e.target.value))}
          className="w-32 accent-brand-500"
        />
      </label>

      <div className="ml-auto flex items-center gap-1">
        {subtitles.some(needsReview) && (
          <span className="mr-2 flex items-center gap-2 text-xs text-txt-muted whitespace-nowrap">
            <span className="w-[18px] h-2.5 rounded-[3px] border-[1.5px] border-dashed border-warn bg-warn/15" aria-hidden />
            {t('timeline.review')}
          </span>
        )}
        {mode === 'edit' && (
          <>
            <IconButton label={t('timeline.autoPause')} pressed={autoPause} onClick={() => onAutoPauseChange(!autoPause)}>
              <TimerReset size={16} />
            </IconButton>
            <IconButton label={t('timeline.snapping')} pressed={isSnapping} onClick={() => onSnappingChange(!isSnapping)}>
              <Magnet size={16} />
            </IconButton>
          </>
        )}
        {trackCount < MAX_TRACKS && (
          <Button variant="secondary" size="sm" icon={<Plus size={15} />} title={t('tracks.addHint')} disabled={isProcessing} onClick={handleAddTrack} className="mx-1">
            {t('tracks.add')}
          </Button>
        )}
        <IconButton label={t('timeline.zoomOut')} onClick={() => onZoom(-1)}><ZoomOut size={16} /></IconButton>
        <button
          type="button"
          title={t('timeline.zoomReset')}
          onClick={() => onZoom(0)}
          className="w-14 h-8 rounded-lg text-center font-mono text-xs text-txt-muted hover:text-txt-main hover:bg-bg-hover"
        >
          ×{zoomLevel < 10 ? Number(zoomLevel.toFixed(1)) : Math.round(zoomLevel)}
        </button>
        <IconButton label={t('timeline.zoomIn')} onClick={() => onZoom(1)}><ZoomIn size={16} /></IconButton>
      </div>
    </div>
  );
};
