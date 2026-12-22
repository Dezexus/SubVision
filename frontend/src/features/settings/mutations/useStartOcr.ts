import { useMutation } from '@tanstack/react-query';
import { api } from '../../../shared/api';
import { getApiErrorMessage } from '../../../shared/lib/errors';
import { useProcessingStore } from '../../../store/processingStore';
import { useUIStore } from '../../../store/uiStore';
import type { ProcessConfig } from '../../../types';
import { translate } from '../../../i18n';

/**
 * Mutation hook for initiating the OCR extraction process.
 */
export function useStartOcr() {
  const setProcessing = useProcessingStore((s) => s.setProcessing);
  const setActiveOcrJobId = useProcessingStore((s) => s.setActiveOcrJobId);
  const setActiveBlurJobId = useProcessingStore((s) => s.setActiveBlurJobId);
  const addToast = useUIStore((s) => s.addToast);

  const mutation = useMutation({
    mutationFn: async (config: ProcessConfig) => {
      return await api.startProcessing(config);
    },
    onMutate: () => {
      // Drop the numbers of the previous job.
      useProcessingStore.getState().updateProgress(0, 0);
      setProcessing(true);
      setActiveBlurJobId(null);
    },
    onSuccess: (data) => {
      // The job is accepted: its cues replace the current ones (undo brings them back).
      useProcessingStore.getState().clearSubtitles();
      setActiveOcrJobId(data.job_id);
    },
    onError: (err: unknown) => {
      setProcessing(false);
      setActiveOcrJobId(null);
      const msg = getApiErrorMessage(err, translate('toasts.ocrStartFailed'));
      addToast(msg, 'error');
    }
  });

  return { execute: mutation.mutateAsync };
}