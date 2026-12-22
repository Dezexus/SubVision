import { useEffect, useId, useState } from 'react';
import { ArrowRight, Check, CheckCircle2, Crop, ScanSearch } from 'lucide-react';
import { useVideoStore } from '../../../store/videoStore';
import { useProcessingStore } from '../../../store/processingStore';
import { useConfigStore } from '../../../store/configStore';
import { useUIStore } from '../../../store/uiStore';
import { setWorkspaceMode } from '../../../store/workspace';
import { Button, ConfirmDialog, Disclosure, Hint, LinkButton, Notice, SidePanel, Slider } from '../../../shared/ui';
import { cueFrame, needsReview, trackOf } from '../../../shared/lib';
import { JobProgress } from '../../../components/JobProgress';
import { ImportSrtButton } from '../../results';
import { useFindRegion } from '../mutations/useFindRegion';
import { useStartOcr } from '../mutations/useStartOcr';
import { useDefaultProcessConfigQuery } from '../queries/useDefaultProcessConfigQuery';
import { useLanguagesQuery } from '../queries/useLanguagesQuery';
import { useTranslation } from '../../../i18n';
import { useTrackLabel } from '../../../hooks/useTrackLabel';
import type { Roi } from '../../../types';

/** Paddle language codes that are not ISO codes. */
const ISO_CODES: Record<string, string> = { ch: 'zh', german: 'de', korean: 'ko', japan: 'ja' };

/** Language name in the interface language. */
function languageName(code: string, fallback: string, locale: string): string {
  const name = new Intl.DisplayNames([locale], { type: 'language', fallback: 'none' }).of(ISO_CODES[code] ?? code);
  return name ? name[0].toUpperCase() + name.slice(1) : fallback;
}

const isSet = (roi: Roi | undefined): roi is Roi => !!roi && roi[2] > 0 && roi[3] > 0;

/** Recognition stage: where the subtitles are, their language, and the start. */
export const SettingsPanel = () => {
  const { t, locale } = useTranslation();
  const label = useTrackLabel();
  const selectId = useId();
  const metadata = useVideoStore((s) => s.metadata);
  const clientId = useVideoStore((s) => s.clientId);
  const rois = useVideoStore((s) => s.rois);
  const activeTrack = useVideoStore((s) => s.activeTrack);
  const setActiveTrack = useVideoStore((s) => s.setActiveTrack);
  const setCurrentFrame = useVideoStore((s) => s.setCurrentFrame);
  const subtitles = useProcessingStore((s) => s.subtitles);
  const isProcessing = useProcessingStore((s) => s.isProcessing);
  const setCueFilter = useUIStore((s) => s.setCueFilter);
  const config = useConfigStore((s) => s.config);
  const setConfig = useConfigStore((s) => s.setConfig);
  const applyDefaults = useConfigStore((s) => s.applyDefaults);

  const { execute: startOcr } = useStartOcr();
  const { execute: findRegion } = useFindRegion();
  const { data: serverDefaults } = useDefaultProcessConfigQuery();
  const { data: languages = [{ code: 'en', name: 'English' }] } = useLanguagesQuery();
  const [confirmRestart, setConfirmRestart] = useState(false);

  useEffect(() => {
    if (serverDefaults) applyDefaults(serverDefaults);
  }, [serverDefaults, applyDefaults]);

  if (!metadata) return null;

  const many = rois.length > 1;
  const roi = rois[activeTrack];
  // Without a box a region would mean the whole frame: slow and full of noise.
  const missing = rois.findIndex((r) => !isSet(r));
  const doubtful = subtitles.filter(needsReview);

  const start = () => {
    setConfirmRestart(false);
    if (missing >= 0) return;
    // A failure is shown by the mutation itself.
    startOcr({ ...config, filename: metadata.filename, client_id: clientId, roi: rois[0], rois }).catch(() => {});
  };

  const find = () => {
    // A failure is shown by the mutation itself.
    findRegion({
      filename: metadata.filename,
      client_id: clientId,
      languages: config.languages,
      track: activeTrack,
      exclude: rois.filter((r, i) => i !== activeTrack && isSet(r)),
    }).catch(() => {});
  };

  const goToEdit = () => {
    setCueFilter(doubtful.length > 0 ? 'review' : 'all');
    const first = doubtful.find((s) => trackOf(s) === activeTrack) ?? doubtful[0];
    if (first) {
      setActiveTrack(trackOf(first));
      setCurrentFrame(cueFrame(first, metadata.fps));
    }
    setWorkspaceMode('edit');
  };

  const regionHint = missing >= 0 && (many ? t('ocr.regionMissing', { name: label(missing) }) : t('ocr.regionFirst'));

  const footer = isProcessing ? <JobProgress /> : subtitles.length > 0 ? (
    <>
      <div className="flex gap-2.5">
        <CheckCircle2 size={18} className="shrink-0 mt-px text-ok" aria-hidden />
        <div>
          <p className="font-semibold">{t('ocr.found', { count: subtitles.length })}</p>
          <p className={doubtful.length > 0 ? 'text-[13px] text-warn' : 'text-[13px] text-txt-muted'}>
            {doubtful.length > 0 ? t('ocr.doubtful', { count: doubtful.length }) : t('ocr.allSure')}
          </p>
        </div>
      </div>
      <Button onClick={goToEdit}>{t('ocr.next')}<ArrowRight size={16} aria-hidden /></Button>
      <div className="flex justify-center gap-4">
        <LinkButton disabled={missing >= 0} title={regionHint || undefined} onClick={() => setConfirmRestart(true)}>{t('ocr.again')}</LinkButton>
      </div>
    </>
  ) : (
    <>
      <Button disabled={missing >= 0} aria-describedby={regionHint ? 'ocr-start-hint' : undefined} onClick={start}>{t('ocr.start')}</Button>
      {regionHint && <p id="ocr-start-hint" className="text-center text-[13px] text-txt-muted">{regionHint}</p>}
      <div className="flex justify-center">
        <ImportSrtButton label={t('ocr.importTitle')} onImported={() => { setCueFilter('all'); setWorkspaceMode('edit'); }}>
          {t('ocr.import')}
        </ImportSrtButton>
      </div>
    </>
  );

  return (
    <SidePanel title={t('modes.ocr')} footer={footer}>
      {isSet(roi) ? (
        <Notice tone="ok" icon={<Check size={18} />} title={many ? t('ocr.regionSetFor', { name: label(activeTrack) }) : t('ocr.regionSet')}>
          {t('ocr.regionSetHint', { w: roi[2], h: roi[3] })}
        </Notice>
      ) : (
        <Notice tone="todo" icon={<Crop size={18} />} title={many ? t('ocr.regionTodoFor', { name: label(activeTrack) }) : t('ocr.regionTodo')}>
          {t('ocr.regionTodoHint')}
        </Notice>
      )}

      <div className="flex flex-col gap-2">
        <Button variant="secondary" icon={<ScanSearch size={17} />} disabled={isProcessing} onClick={find}>
          {isSet(roi) ? t('ocr.findAgain') : t('ocr.find')}
        </Button>
        <Hint>{t('ocr.findHint')}</Hint>
      </div>

      <div className="flex flex-col gap-2">
        <label htmlFor={selectId} className="font-semibold">{t('ocr.language')}</label>
        <select
          id={selectId}
          disabled={isProcessing}
          value={config.languages}
          onChange={(e) => setConfig({ languages: e.target.value })}
          className="h-9 px-2 rounded-lg border border-border-strong bg-bg-main disabled:opacity-45"
        >
          {languages.map(({ code, name }) => <option key={code} value={code}>{languageName(code, name, locale)}</option>)}
        </select>
      </div>

      {!many && <Hint>{t('ocr.moreTracks')}</Hint>}

      <Disclosure label={t('ocr.advanced')}>
        <Slider
          label={t('ocr.minConfidence')}
          min={50} max={100} step={1} suffix="%"
          disabled={isProcessing}
          value={config.conf_threshold ?? 85}
          onChange={(e) => setConfig({ conf_threshold: Number(e.target.value) })}
        />
        <div className="flex flex-col gap-2">
          <Slider
            label={t('ocr.step')}
            min={1} max={10} step={1}
            disabled={isProcessing}
            value={config.step ?? 3}
            onChange={(e) => setConfig({ step: Number(e.target.value) })}
          />
          <Hint>{t('ocr.stepHint')}</Hint>
        </div>
        <label className="flex gap-2.5">
          <input
            type="checkbox"
            disabled={isProcessing}
            checked={config.smart_skip ?? true}
            onChange={(e) => setConfig({ smart_skip: e.target.checked })}
            className="shrink-0 w-[18px] h-[18px] mt-px accent-brand-500"
          />
          <span>
            <span className="font-semibold">{t('ocr.skipStatic')}</span>
            <Hint>{t('ocr.skipStaticHint')}</Hint>
          </span>
        </label>
      </Disclosure>

      <ConfirmDialog
        open={confirmRestart}
        title={t('ocr.againTitle')}
        description={t('ocr.againText')}
        confirmLabel={t('ocr.again')}
        cancelLabel={t('common.cancel')}
        onConfirm={start}
        onCancel={() => setConfirmRestart(false)}
      />
    </SidePanel>
  );
};
