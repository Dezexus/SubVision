import { useMutation } from '@tanstack/react-query';
import { api } from '../../../shared/api';
import type { FindRegionConfig } from '../../../shared/api/process';
import { getApiErrorMessage } from '../../../shared/lib/errors';
import { useProcessingStore } from '../../../store/processingStore';
import { useUIStore } from '../../../store/uiStore';
import { translate } from '../../../i18n';

/** Starts the search for the subtitle region. The recognised cues stay as they are. */
export function useFindRegion() {
  const setProcessing = useProcessingStore((s) => s.setProcessing);
  const setActiveOcrJobId = useProcessingStore((s) => s.setActiveOcrJobId);
  const setActiveBlurJobId = useProcessingStore((s) => s.setActiveBlurJobId);
  const addToast = useUIStore((s) => s.addToast);

  const mutation = useMutation({
    mutationFn: (config: FindRegionConfig) => api.findRegion(config),
    onMutate: () => {
      useProcessingStore.getState().updateProgress(0, 0);
      setProcessing(true);
      setActiveBlurJobId(null);
    },
    onSuccess: (data) => setActiveOcrJobId(data.job_id),
    onError: (err: unknown) => {
      setProcessing(false);
      setActiveOcrJobId(null);
      addToast(getApiErrorMessage(err, translate('toasts.findStartFailed')), 'error');
    },
  });

  return { execute: mutation.mutateAsync };
}
