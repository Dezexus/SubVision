import React, { useState } from 'react';
import ReactCrop, { type Crop, type PercentCrop } from 'react-image-crop';
import { AlertTriangle, Captions, Eye, Frame, Loader2 } from 'lucide-react';
import { useVideoStore } from '../../../store/videoStore';
import { useBlurStore } from '../../../store/blurStore';
import { useProcessingStore } from '../../../store/processingStore';
import { useWorkspaceMode } from '../../../store/workspace';
import { useVideoFrame } from '../hooks/useVideoFrame';
import type { Player } from '../hooks/usePlayer';
import { CueOverlay } from './CueOverlay';
import { ZoneOverlay } from './ZoneOverlay';
import { cn, trackColor } from '../../../shared/lib';
import { Button } from '../../../shared/ui';
import { useTranslation } from '../../../i18n';
import { useTrackLabel } from '../../../hooks/useTrackLabel';
import type { Roi, VideoMetadata } from '../../../types';

/** A drawn box smaller than this (video pixels) is a stray click, not a region. */
const MIN_REGION_PX = 8;
const isStray = (roi: Roi) => roi[2] < MIN_REGION_PX || roi[3] < MIN_REGION_PX;

/** Stored ROI (video pixels) → ReactCrop selection in percent. */
function roiToCrop(roi: Roi | undefined, metadata: VideoMetadata | null): Crop | undefined {
  if (!roi || !metadata || roi[2] <= 0 || roi[3] <= 0) return undefined;
  const [x, y, w, h] = roi;
  return {
    unit: '%',
    x: (x / metadata.width) * 100,
    y: (y / metadata.height) * 100,
    width: (w / metadata.width) * 100,
    height: (h / metadata.height) * 100,
  };
}

export const VideoCanvas = ({ player }: { player: Player }) => {
  const { videoRef, src, isPlaying, heldFrame, onPlaying, onPause } = player;
  const { t } = useTranslation();
  const label = useTrackLabel();
  const metadata = useVideoStore((s) => s.metadata);
  const currentFrameIndex = useVideoStore((s) => s.currentFrameIndex);
  const rois = useVideoStore((s) => s.rois);
  const activeTrack = useVideoStore((s) => s.activeTrack);
  const setRoi = useVideoStore((s) => s.setRoi);
  const setActiveTrack = useVideoStore((s) => s.setActiveTrack);
  const isProcessing = useProcessingStore((s) => s.isProcessing);
  const blurPreviewUrl = useBlurStore((s) => s.blurPreviewUrl);
  const mode = useWorkspaceMode();

  const [showOriginal, setShowOriginal] = useState(false);
  const [showCues, setShowCues] = useState(true);
  const [showZones, setShowZones] = useState(true);

  // The box being drawn; the stored region replaces it whenever that changes.
  const roi: Roi | undefined = rois[activeTrack];
  const [crop, setCrop] = useState<Crop | undefined>(() => roiToCrop(roi, metadata));
  const [cropSource, setCropSource] = useState({ roi, metadata });
  if (cropSource.roi !== roi || cropSource.metadata !== metadata) {
    setCropSource({ roi, metadata });
    setCrop(roiToCrop(roi, metadata));
  }

  const { imgSrc, readyFrame, isLoading, error } = useVideoFrame(metadata, currentFrameIndex, !isPlaying);

  if (!metadata) return null;

  // After a pause the player covers the frame until its still image arrives.
  const videoVisible = isPlaying
    || (heldFrame === currentFrameIndex && readyFrame !== currentFrameIndex);

  const onCropComplete = (_pixels: unknown, percent: PercentCrop) => {
    const next: Roi = [
      Math.round((percent.x / 100) * metadata.width),
      Math.round((percent.y / 100) * metadata.height),
      Math.round((percent.width / 100) * metadata.width),
      Math.round((percent.height / 100) * metadata.height),
    ];
    // ReactCrop also calls this on press, when a new box is still empty.
    if (!isStray(next)) setRoi(next);
  };

  // A stray click ends with a tiny box: bring the stored region back.
  const onDragEnd = () => {
    const { width = 0, height = 0 } = crop ?? {};
    if (isStray([0, 0, (width / 100) * metadata.width, (height / 100) * metadata.height])) setCrop(roiToCrop(roi, metadata));
  };

  const hasRegion = !!roi && roi[2] > 0 && roi[3] > 0;
  const manyRegions = rois.length > 1;
  const aspect = metadata.width / metadata.height;
  const isBlur = mode === 'blur';
  const stillSrc = isBlur && !showOriginal ? blurPreviewUrl ?? imgSrc : imgSrc;

  const still = (
    <img
      src={stillSrc ?? undefined}
      alt={t('editor.frameAlt')}
      className={cn('w-full h-full block object-fill select-none', videoVisible && 'opacity-0')}
      onDragStart={(e) => e.preventDefault()}
    />
  );

  const tag = (track: number) => (
    <span className={cn('absolute bottom-full -left-0.5 px-2 py-0.5 rounded-t text-xs font-semibold text-brand-ink whitespace-nowrap pointer-events-none', trackColor(track).bg)}>
      {manyRegions ? label(track) : t('editor.region')}
    </span>
  );

  return (
    <div className="flex-1 min-h-0 grid place-items-center [container-type:size]">
      <div
        className="relative overflow-hidden rounded-lg bg-bg-deep select-none [container-type:inline-size]"
        style={{
          width: `min(100cqw, calc(100cqh * ${aspect}))`,
          aspectRatio: aspect,
          '--track': trackColor(activeTrack).css,
        } as React.CSSProperties}
      >
        <video
          ref={videoRef}
          src={src}
          preload="metadata"
          playsInline
          onPlaying={onPlaying}
          onPause={onPause}
          className={cn('absolute inset-0 w-full h-full object-fill', !videoVisible && 'opacity-0')}
        />

        {imgSrc && mode === 'ocr' && (
          <>
            <ReactCrop
              crop={crop}
              disabled={isProcessing}
              onChange={(_pixels, percent) => setCrop(percent)}
              onComplete={onCropComplete}
              onDragEnd={onDragEnd}
              className="w-full h-full block"
            >
              {still}
            </ReactCrop>
            {rois.map((other, track) => track !== activeTrack && other[2] > 0 && other[3] > 0 && (
              <button
                key={track}
                type="button"
                onClick={() => setActiveTrack(track)}
                aria-label={label(track)}
                className={cn('absolute z-10 border-2 border-dashed', trackColor(track).border)}
                style={{
                  left: `${(other[0] / metadata.width) * 100}%`,
                  top: `${(other[1] / metadata.height) * 100}%`,
                  width: `${(other[2] / metadata.width) * 100}%`,
                  height: `${(other[3] / metadata.height) * 100}%`,
                }}
              >
                {tag(track)}
              </button>
            ))}
            {hasRegion && crop && (
              <div className="absolute z-10 h-0" style={{ left: `${crop.x}%`, top: `${crop.y}%` }}>{tag(activeTrack)}</div>
            )}
            {!hasRegion && !crop?.width && !isProcessing && (
              <p className="absolute z-20 left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 px-3.5 py-2 rounded-lg border border-border-strong bg-bg-main/85 text-[13px] text-center pointer-events-none">
                {manyRegions ? t('editor.drawRegionFor', { name: label(activeTrack) }) : t('editor.drawRegion')}
              </p>
            )}
          </>
        )}

        {imgSrc && mode !== 'ocr' && <div className="absolute inset-0">{still}</div>}

        {mode === 'edit' && (
          <>
            {showCues && <CueOverlay metadata={metadata} />}
            <Button
              variant="secondary"
              size="sm"
              icon={<Captions size={15} />}
              title={t('editor.cuesHint')}
              aria-pressed={showCues}
              className={cn('absolute z-20 right-3 top-3 bg-bg-main/85', showCues && 'text-brand-500 border-brand-500')}
              onClick={() => setShowCues(!showCues)}
            >
              {t('editor.cues')}
            </Button>
          </>
        )}

        {isBlur && (
          <>
            <ZoneOverlay
              metadata={metadata}
              showFrames={showZones}
              isPlaying={isPlaying}
              liveBlur={!showOriginal && (videoVisible || !blurPreviewUrl)}
            />
            <div className="absolute z-20 right-3 bottom-3 flex gap-2">
              <Button
                variant="secondary"
                size="sm"
                icon={<Frame size={15} />}
                aria-pressed={showZones}
                className={cn('bg-bg-main/85', showZones && 'text-brand-500 border-brand-500')}
                onClick={() => setShowZones(!showZones)}
              >
                {t('editor.zones')}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                icon={<Eye size={15} />}
                aria-pressed={showOriginal}
                className={cn('bg-bg-main/85', showOriginal && 'text-brand-500 border-brand-500')}
                onClick={() => setShowOriginal(!showOriginal)}
              >
                {t('editor.original')}
              </Button>
            </div>
          </>
        )}

        {error && !isLoading && !videoVisible && (
          <div className="absolute inset-0 z-30 flex flex-col items-center justify-center gap-3 bg-black/80">
            <AlertTriangle size={32} className="text-danger" />
            <p className="text-sm px-4 text-center">{error}</p>
          </div>
        )}
        {isLoading && !error && !videoVisible && (
          <Loader2 className="absolute z-20 top-3 left-3 animate-spin text-brand-500" size={22} />
        )}
      </div>
    </div>
  );
};
