import { useStartJob } from '../../../hooks/useStartJob';
import { api } from '../../../shared/api';
import { useProcessingStore } from '../../../store/processingStore';

/** Starts the recognition of the subtitles. */
export const useStartOcr = () => useStartJob({
  request: api.startProcessing,
  failedKey: 'toasts.ocrStartFailed',
  // Drop the numbers of the previous job.
  onStart: () => useProcessingStore.getState().updateProgress(0, 0),
  // Its cues replace the current ones (undo brings them back).
  onAccepted: () => useProcessingStore.getState().clearSubtitles(),
});
