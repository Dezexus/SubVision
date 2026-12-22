import { Fragment } from 'react';
import { Check, Lock } from 'lucide-react';
import { useProcessingStore } from '../store/processingStore';
import { useUIStore } from '../store/uiStore';
import { setWorkspaceMode, useWorkspaceMode, type WorkspaceMode } from '../store/workspace';
import { cn, needsReview } from '../shared/lib';
import { useTranslation } from '../i18n';

const STAGES: WorkspaceMode[] = ['ocr', 'edit', 'blur'];

/** Recognition → editing → removal. A locked stage says why when clicked. */
export const StageStepper = () => {
  const { t } = useTranslation();
  const current = useWorkspaceMode();
  const subtitles = useProcessingStore((s) => s.subtitles);
  const isProcessing = useProcessingStore((s) => s.isProcessing);
  const rendered = useProcessingStore((s) => !!s.renderedVideoUrl);
  const addToast = useUIStore((s) => s.addToast);

  const hasSubtitles = subtitles.length > 0;
  const done: Record<WorkspaceMode, boolean> = {
    ocr: hasSubtitles && !isProcessing,
    edit: hasSubtitles && !isProcessing && !subtitles.some(needsReview),
    blur: rendered,
  };

  const lockReason = (stage: WorkspaceMode): string | null => {
    if (stage === current) return null;
    if (isProcessing) return t('modes.busy');
    if (stage !== 'ocr' && !hasSubtitles) return t('modes.needSubtitles');
    return null;
  };

  return (
    <nav aria-label={t('modes.label')} className="flex items-center gap-1">
      {STAGES.map((stage, i) => {
        const reason = lockReason(stage);
        const isCurrent = stage === current;
        const isDone = done[stage] && !isCurrent;
        return (
          <Fragment key={stage}>
            {i > 0 && <span className="w-5 h-px bg-border-strong max-lg:hidden" aria-hidden />}
            <button
              type="button"
              aria-current={isCurrent ? 'step' : undefined}
              aria-disabled={!!reason}
              title={reason ?? undefined}
              onClick={() => (reason ? addToast(reason) : setWorkspaceMode(stage))}
              className={cn(
                'flex items-center gap-2 h-9 px-3 rounded-lg text-sm font-semibold whitespace-nowrap transition-colors',
                isCurrent ? 'bg-brand-500/15 text-brand-500' : 'text-txt-muted',
                reason ? 'opacity-60 cursor-not-allowed!' : !isCurrent && 'hover:bg-bg-hover hover:text-txt-main',
              )}
            >
              {reason ? <Lock size={15} aria-hidden /> : (
                <span className={cn(
                  'grid place-items-center w-[22px] h-[22px] rounded-full border-[1.5px] border-current text-xs',
                  isCurrent && 'bg-brand-500 border-brand-500 text-brand-ink',
                  isDone && 'text-ok',
                )}>
                  {isDone ? <Check size={13} strokeWidth={3} aria-hidden /> : i + 1}
                </span>
              )}
              {t(`modes.${stage}`)}
            </button>
          </Fragment>
        );
      })}
    </nav>
  );
};
