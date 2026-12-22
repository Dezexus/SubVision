import { useMutation } from '@tanstack/react-query';
import { api } from '../shared/api';
import { useProcessingStore } from '../store/processingStore';

/** Stops the running job, whatever its kind. */
export async function stopActiveJob(): Promise<void> {
  const store = useProcessingStore.getState();
  const jobId = store.activeOcrJobId ?? store.activeBlurJobId;
  if (!jobId) return;
  store.setStoppedJobId(jobId);
  store.setProcessing(false);
  try {
    await api.stopProcessing(jobId);
  } finally {
    // Another job may have been started while the request was on its way.
    const now = useProcessingStore.getState();
    if (now.activeOcrJobId === jobId) now.setActiveOcrJobId(null);
    if (now.activeBlurJobId === jobId) now.setActiveBlurJobId(null);
  }
}

export function useStopJob() {
  const { mutate } = useMutation({
    mutationFn: stopActiveJob,
    onError: (e) => console.error('Failed to send stop signal', e),
  });

  return { execute: () => mutate() };
}
