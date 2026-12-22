import React, { useEffect } from 'react';
import { useShallow } from 'zustand/react/shallow';
import { AlignCenter, AlignLeft, AlignRight, CheckCircle2, Download, Loader2, Move } from 'lucide-react';
import { useVideoStore } from '../../../store/videoStore';
import { useProcessingStore } from '../../../store/processingStore';
import { allTrackSettings, settingsForTrack, useBlurStore } from '../../../store/blurStore';
import { useTrackLabel } from '../../../hooks/useTrackLabel';
import { Button, Disclosure, Field, Hint, LinkButton, Notice, Segmented, SidePanel, Slider } from '../../../shared/ui';
import { cn, countTracks, downloadFile, exportStem, exportWithSuffix, subtitleAt, trackOf } from '../../../shared/lib';
import { calculateTextRect, DEFAULT_FIT_PADDING, PLACEHOLDER_TEXT } from '../../../shared/lib/textGeometry';
import { JobProgress } from '../../../components/JobProgress';
import { useBlurPreview } from '../hooks/useBlurPreview';
import { useStartBlurRender } from '../mutations/useStartBlurRender';
import { useDefaultBlurSettingsQuery } from '../queries/useDefaultBlurSettingsQuery';
import { useTranslation } from '../../../i18n';
import type { BlurSettings } from '../../../types';

/** Removal stage: how to remove the text and where; the zones themselves are on the frame. */
export const BlurControlPanel = () => {
  const { t } = useTranslation();
  const label = useTrackLabel();
  const metadata = useVideoStore((s) => s.metadata);
  const clientId = useVideoStore((s) => s.clientId);
  const currentFrameIndex = useVideoStore((s) => s.currentFrameIndex);
  const rois = useVideoStore((s) => s.rois);
  const activeTrack = useVideoStore((s) => s.activeTrack);

  const isProcessing = useProcessingStore((s) => s.isProcessing);
  const renderedVideoUrl = useProcessingStore((s) => s.renderedVideoUrl);
  const updateProgress = useProcessingStore((s) => s.updateProgress);
  const subtitles = useProcessingStore((s) => s.subtitles);

  const trackState = useBlurStore(useShallow((s) => ({
    trackSettings: s.trackSettings, defaultBlurSettings: s.defaultBlurSettings, shared: s.shared,
  })));
  const storeDefaults = trackState.defaultBlurSettings;
  const setTrackSettings = useBlurStore((s) => s.setTrackSettings);
  const setDefaultBlurSettings = useBlurStore((s) => s.setDefaultBlurSettings);
  const resetTrack = useBlurStore((s) => s.resetTrack);
  const setShared = useBlurStore((s) => s.setShared);
  const setPositioned = useBlurStore((s) => s.setPositioned);
  const setBlurPreviewUrl = useBlurStore((s) => s.setBlurPreviewUrl);

  const trackCount = countTracks(rois.length, subtitles);
  const track = Math.min(activeTrack, trackCount - 1);
  const settings = settingsForTrack(trackState, track);

  const cues = subtitles.filter((s) => trackOf(s) === track && s.text.trim());
  const unmeasured = cues.filter((s) => !s.box).length;
  const canFit = cues.length > unmeasured;
  const fits = canFit && settings.fit_text !== false;

  const { data: defaultBlurSettings } = useDefaultBlurSettingsQuery();
  const { isPreviewUpdating } = useBlurPreview(metadata, trackState, subtitles, currentFrameIndex, setBlurPreviewUrl);
  const { execute: startBlurRender } = useStartBlurRender();

  const videoHeight = metadata?.height || 1080;
  const videoWidth = metadata?.width || 1920;
  const halfWidth = Math.round(videoWidth / 2);

  const clampOffset = (value: number) => Math.max(-halfWidth, Math.min(halfWidth, Math.round(value)));

  /**
   * Zone position that matches a region: baseline at its bottom, anchored at
   * its left edge, center or right edge depending on the track's alignment.
   */
  const positionFromRoi = (i: number): Partial<BlurSettings> | null => {
    const roi = rois[i];
    if (!roi || roi[2] <= 0 || roi[3] <= 0) return null;
    const align = settingsForTrack(useBlurStore.getState(), i).align ?? 'center';
    const anchor = align === 'left' ? roi[0] : align === 'right' ? roi[0] + roi[2] : roi[0] + roi[2] / 2;
    return {
      y: Math.max(0, Math.min(videoHeight, roi[1] + roi[3])),
      x_offset: clampOffset(anchor - videoWidth / 2),
    };
  };

  /** Switch alignment without moving the zone: re-anchor at its current edge. */
  const handleAlignChange = (align: BlurSettings['align']) => {
    if (align === settings.align || !metadata) return;
    const time = currentFrameIndex / metadata.fps;
    const cue = subtitleAt(subtitles.filter((s) => trackOf(s) === track), time);
    const rect = calculateTextRect(cue?.text.trim() || PLACEHOLDER_TEXT, videoWidth, videoHeight, settings);
    const anchor = align === 'left' ? rect.x : align === 'right' ? rect.x + rect.w : rect.x + rect.w / 2;
    setTrackSettings(track, { align, x_offset: clampOffset(anchor - videoWidth / 2) });
  };

  // (Re)apply server defaults once they load or after a project reset cleared them.
  useEffect(() => {
    if (defaultBlurSettings && !storeDefaults) setDefaultBlurSettings(defaultBlurSettings);
  }, [defaultBlurSettings, storeDefaults, setDefaultBlurSettings]);

  // Zones the user has not placed follow their regions.
  useEffect(() => {
    if (!metadata || !storeDefaults) return;
    rois.forEach((_, i) => {
      const position = positionFromRoi(i);
      if (!position || useBlurStore.getState().positioned[i]) return;
      const current = settingsForTrack(useBlurStore.getState(), i);
      if (current.y !== position.y || (current.x_offset ?? 0) !== position.x_offset) setTrackSettings(i, position);
    });
    // positionFromRoi only reads rois and the video size listed here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rois, metadata, videoHeight, videoWidth, storeDefaults, setTrackSettings]);

  if (!metadata) return null;

  const stem = exportStem(metadata.original_filename, metadata.filename);
  const resultName = renderedVideoUrl
    ? exportWithSuffix(stem, `_blurred${renderedVideoUrl.match(/\.[a-z0-9]+$/i)?.[0] || '.mp4'}`)
    : '';

  const handleRender = () => {
    updateProgress(0, metadata.total_frames);
    // A failure is shown by the mutation itself.
    startBlurRender({
      filename: metadata.filename,
      original_filename: metadata.original_filename || metadata.filename,
      client_id: clientId,
      subtitles,
      blur_settings: settingsForTrack(trackState, 0),
      track_blur_settings: allTrackSettings(trackState, trackCount),
    }).catch(() => {});
  };

  const handleReset = () => {
    resetTrack(track);
    setPositioned(track, false);
    if (defaultBlurSettings) {
      const { mode, sigma, feather } = defaultBlurSettings;
      setShared({ mode, sigma, feather });
    }
    const position = positionFromRoi(track);
    if (position) setTrackSettings(track, position);
  };

  const place = (position: Partial<BlurSettings>) => {
    setPositioned(track, true);
    setTrackSettings(track, position);
  };
  const number = (apply: (value: number) => void) => (e: React.ChangeEvent<HTMLInputElement>) => apply(Number(e.target.value));

  const footer = isProcessing ? <JobProgress /> : renderedVideoUrl ? (
    <>
      <div className="flex gap-2.5">
        <CheckCircle2 size={18} className="shrink-0 mt-px text-ok" aria-hidden />
        <div className="min-w-0">
          <p className="font-semibold">{t('blur.ready')}</p>
          <Hint className="truncate">{resultName}</Hint>
        </div>
      </div>
      <Button icon={<Download size={17} />} onClick={() => downloadFile(renderedVideoUrl, resultName)}>{t('blur.download')}</Button>
      <div className="flex justify-center">
        <LinkButton onClick={handleRender}>{t('blur.renderAgain')}</LinkButton>
      </div>
    </>
  ) : (
    <Button disabled={subtitles.length === 0} onClick={handleRender}>{t('blur.render')}</Button>
  );

  const methods = [
    { mode: 'hybrid' as const, title: t('blur.modeHybrid'), text: t('blur.modeHybridHint') },
    { mode: 'blur' as const, title: t('blur.modeBlur'), text: t('blur.modeBlurHint') },
  ];

  return (
    <SidePanel
      title={t('modes.blur')}
      aside={isPreviewUpdating && <Loader2 size={15} className="animate-spin text-brand-500" aria-label={t('blur.updating')} />}
      footer={footer}
    >
      <Notice tone="ok" icon={<Move size={18} />} title={trackCount > 1 ? t('blur.zonesTitle') : t('blur.zoneTitle')}>
        {t(fits ? 'blur.zoneHintFitted' : 'blur.zoneHint')}
      </Notice>

      {canFit && (
        <label className="flex gap-2.5">
          <input
            type="checkbox"
            disabled={isProcessing}
            checked={fits}
            onChange={(e) => setTrackSettings(track, { fit_text: e.target.checked })}
            className="shrink-0 w-[18px] h-[18px] mt-px accent-brand-500"
          />
          <span>
            <span className="font-semibold">{trackCount > 1 ? t('blur.fitFor', { name: label(track) }) : t('blur.fit')}</span>
            <Hint>{t('blur.fitHint')}</Hint>
          </span>
        </label>
      )}
      {fits && (
        <Slider
          label={t('blur.fitPadding')} max={60} suffix="px" disabled={isProcessing}
          value={settings.fit_padding ?? DEFAULT_FIT_PADDING}
          onChange={number((fit_padding) => setTrackSettings(track, { fit_padding }))}
        />
      )}

      <Field label={t('blur.method')}>
        <div role="radiogroup" aria-label={t('blur.method')} className="flex flex-col gap-2">
          {methods.map(({ mode, title, text }) => (
            <button
              key={mode}
              type="button"
              role="radio"
              aria-checked={settings.mode === mode}
              disabled={isProcessing}
              onClick={() => setShared({ mode })}
              className={cn(
                'px-3 py-2.5 rounded-lg border text-left disabled:opacity-60',
                settings.mode === mode ? 'border-brand-500 bg-brand-500/15' : 'border-border-main hover:bg-bg-hover',
              )}
            >
              <span className="block font-semibold">{title}</span>
              <span className="block text-[13px] leading-snug text-txt-muted">{text}</span>
            </button>
          ))}
        </div>
      </Field>

      <Slider label={t('blur.strength')} max={100} disabled={isProcessing} value={settings.sigma} onChange={number((sigma) => setShared({ sigma }))} />
      <Slider label={t('blur.softness')} max={100} suffix="px" disabled={isProcessing} value={settings.feather} onChange={number((feather) => setShared({ feather }))} />
      {trackCount > 1 && <Hint className="-mt-2">{t('blur.sharedHint')}</Hint>}

      <Field label={t('blur.quality')}>
        <Segmented
          label={t('blur.quality')}
          value={settings.quality ?? 'normal'}
          disabled={isProcessing}
          onChange={(quality) => setShared({ quality })}
          options={[
            { value: 'normal', label: t('blur.qualityNormal') },
            { value: 'high', label: t('blur.qualityHigh') },
            { value: 'max', label: t('blur.qualityMax') },
          ]}
        />
        <Hint>{t('blur.qualityHint')}</Hint>
        {(metadata.bit_depth ?? 8) > 8 && <Hint>{t('blur.bitDepthNote', { bits: metadata.bit_depth ?? 10 })}</Hint>}
      </Field>

      <Disclosure label={trackCount > 1 ? t('blur.exactFor', { name: label(track) }) : t('blur.exact')}>
        {fits && <Hint>{unmeasured > 0 ? t('blur.exactUnmeasured', { count: unmeasured }) : t('blur.exactUnused')}</Hint>}
        <Field label={t('blur.align')}>
          <Segmented
            label={t('blur.align')}
            value={settings.align ?? 'center'}
            disabled={isProcessing}
            onChange={handleAlignChange}
            options={[
              { value: 'left', label: t('blur.alignLeft'), icon: <AlignLeft size={15} aria-hidden /> },
              { value: 'center', label: t('blur.alignCenter'), icon: <AlignCenter size={15} aria-hidden /> },
              { value: 'right', label: t('blur.alignRight'), icon: <AlignRight size={15} aria-hidden /> },
            ]}
          />
          <Hint>{t('blur.alignHint')}</Hint>
        </Field>
        <Slider
          label={t('blur.vertical')} max={videoHeight} suffix="px" disabled={isProcessing}
          value={videoHeight - settings.y}
          onChange={number((v) => place({ y: Math.max(0, Math.min(videoHeight, videoHeight - v)) }))}
        />
        <Slider
          label={t('blur.horizontal')} min={-halfWidth} max={halfWidth} suffix="px" disabled={isProcessing}
          value={settings.x_offset ?? 0}
          onChange={number((v) => place({ x_offset: clampOffset(v) }))}
        />
        <Slider
          label={t('blur.textHeight')} min={10} max={200} step={1} suffix="px" disabled={isProcessing}
          value={settings.font_size}
          onChange={number((font_size) => setTrackSettings(track, { font_size }))}
        />
        <Slider
          label={t('blur.width')} min={0.2} max={5} step={0.05} suffix="×" disabled={isProcessing}
          value={Number(settings.width_multiplier.toFixed(2))}
          onChange={number((width_multiplier) => setTrackSettings(track, { width_multiplier }))}
        />
        <Slider
          label={t('blur.height')} min={0.2} max={5} step={0.05} suffix="×" disabled={isProcessing}
          value={Number((settings.height_multiplier ?? 1.5).toFixed(2))}
          onChange={number((height_multiplier) => setTrackSettings(track, { height_multiplier }))}
        />
      </Disclosure>
      <LinkButton className="self-start" disabled={isProcessing} onClick={handleReset}>{t('blur.reset')}</LinkButton>
    </SidePanel>
  );
};
