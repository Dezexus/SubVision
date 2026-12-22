import { useMutation } from '@tanstack/react-query';
import { translate } from '../i18n';
import { getApiErrorMessage } from '../shared/lib/errors';
import { useProcessingStore } from '../store/processingStore';
import { useUIStore } from '../store/uiStore';
import { bindActiveJobId } from './processingEvents';

interface JobStart<Config> {
  request: (config: Config) => Promise<{ job_id: string }>;
  /** Translation key of the message for a failure the server does not explain. */
  failedKey: string;
  onStart: () => void;
  onAccepted?: () => void;
}

/** Starts a job and keeps the store in step with it. A failure is shown to the user, so callers need not handle it. */
export function useStartJob<Config>({ request, failedKey, onStart, onAccepted }: JobStart<Config>) {
  const { mutate } = useMutation({
    mutationFn: request,
    onMutate: () => {
      const store = useProcessingStore.getState();
      onStart();
      store.setProcessing(true);
      // The client has one job at a time: this one replaces the previous.
      store.setActiveOcrJobId(null);
      store.setActiveBlurJobId(null);
    },
    onSuccess: (data) => {
      onAccepted?.();
      bindActiveJobId(data.job_id);
    },
    onError: (err: unknown) => {
      useProcessingStore.getState().setProcessing(false);
      useUIStore.getState().addToast(getApiErrorMessage(err, translate(failedKey)), 'error');
    },
  });

  return { execute: (config: Config) => mutate(config) };
}
