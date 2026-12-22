import { useStartJob } from '../../../hooks/useStartJob';
import { api } from '../../../shared/api';
import { useProcessingStore } from '../../../store/processingStore';

/** Starts the search for the subtitle region. The recognised cues stay as they are. */
export const useFindRegion = () => useStartJob({
  request: api.findRegion,
  failedKey: 'toasts.findStartFailed',
  onStart: () => useProcessingStore.getState().updateProgress(0, 0),
});
