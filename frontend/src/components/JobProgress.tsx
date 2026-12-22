import { Square } from 'lucide-react';
import { useProcessingStore } from '../store/processingStore';
import { useStopOcr } from '../features/settings/mutations/useStopOcr';
import { useStopBlurRender } from '../features/blur/mutations/useStopBlurRender';
import { Button, Hint } from '../shared/ui';
import { useTranslation } from '../i18n';
import { jobKind } from '../hooks/processingEvents';

/** Replaces a stage's main action while its job runs. */
export const JobProgress = () => {
  const { t } = useTranslation();
  const { current, total, eta } = useProcessingStore((s) => s.progress);
  const isOcr = useProcessingStore((s) => !!s.activeOcrJobId);
  const isFind = useProcessingStore((s) => jobKind(s.activeOcrJobId) === 'find');
  const isRender = useProcessingStore((s) => !!s.activeBlurJobId);
  const found = useProcessingStore((s) => s.subtitles.length);
  const { execute: stopOcr } = useStopOcr();
  const { execute: stopRender } = useStopBlurRender();

  const percent = total > 0 ? Math.min(100, Math.round((current / total) * 100)) : 0;
  const title = isFind ? t('progress.find') : isOcr ? t('progress.ocr') : isRender ? t('progress.render') : t('progress.starting');

  return (
    <>
      <div className="flex items-baseline justify-between gap-3 text-[13px]">
        <span className="font-semibold">{title}</span>
        <span className="font-mono text-txt-muted">{percent}%{/\d/.test(eta) && ` · ${t('progress.eta', { eta })}`}</span>
      </div>
      <div
        role="progressbar"
        aria-label={title}
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
        className="h-1.5 rounded-full bg-border-main overflow-hidden"
      >
        <div className="h-full bg-brand-500 transition-[width] duration-300" style={{ width: `${percent}%` }} />
      </div>
      {isOcr && !isFind && <Hint>{t('progress.found', { count: found })}</Hint>}
      <Button
        variant="secondary"
        icon={<Square size={14} fill="currentColor" />}
        // Until the server returns a job ID there is nothing to stop.
        disabled={!isOcr && !isRender}
        onClick={() => void (isOcr ? stopOcr() : stopRender())}
      >
        {t('progress.stop')}
      </Button>
    </>
  );
};
