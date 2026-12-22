import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';
import { useProcessingStore } from '../store/processingStore';
import { useVideoStore } from '../store/videoStore';
import { useBlurStore } from '../store/blurStore';
import { bindActiveJobId } from '../hooks/processingEvents';
import { api } from '../shared/api';
import { Button } from '../shared/ui';
import { useTranslation } from '../i18n';

export const SessionRecoveryModal: React.FC = () => {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const clientId = useVideoStore((s) => s.clientId);
  const [isHidden, setIsHidden] = useState(false);

  const { data, isLoading } = useQuery({
    queryKey: ['sessionStatus', clientId],
    queryFn: () => api.getSessionStatus(clientId),
    enabled: !!clientId,
    retry: false,
  });

  const activeJob = data?.has_active_job ? data.job_id : null;

  const cancelMutation = useMutation({
    mutationFn: async () => {
      if (!activeJob) return;
      await api.stopProcessing(activeJob);
    },
    onSuccess: () => {
      useProcessingStore.getState().reset();
      useBlurStore.getState().reset();
      useVideoStore.getState().reset();
      queryClient.invalidateQueries({ queryKey: ['sessionStatus'] });
    },
  });

  const handleContinue = () => {
    if (activeJob) {
      bindActiveJobId(activeJob);
      useProcessingStore.setState({ isProcessing: true, stoppedJobId: null });
    }
    setIsHidden(true);
  };

  if (isLoading || !activeJob || cancelMutation.isSuccess || isHidden) return null;

  return (
    <div className="fixed inset-0 z-50 grid place-items-center p-4 bg-black/60">
      <div role="dialog" aria-modal="true" aria-labelledby="session-recovery-title" className="w-full max-w-md p-6 rounded-xl border border-border-strong bg-bg-panel shadow-panel">
        <h2 id="session-recovery-title" className="flex items-center gap-2.5 text-lg font-semibold">
          <Loader2 size={18} className="animate-spin text-brand-500" aria-hidden />
          {t('session.title')}
        </h2>
        <p className="mt-3 mb-6 text-txt-muted">{t('session.description')}</p>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={() => cancelMutation.mutate()} disabled={cancelMutation.isPending}>
            {cancelMutation.isPending ? t('session.stopping') : t('session.cancel')}
          </Button>
          <Button className="w-auto min-h-9" onClick={handleContinue} disabled={cancelMutation.isPending}>{t('session.reconnect')}</Button>
        </div>
      </div>
    </div>
  );
};
