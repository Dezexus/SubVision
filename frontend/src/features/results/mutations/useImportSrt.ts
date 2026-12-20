import { useMutation } from '@tanstack/react-query';
import { api } from '../../../shared/api';
import { getApiErrorMessage } from '../../../shared/lib/errors';
import { useProcessingStore } from '../../../store/processingStore';
import { useUIStore } from '../../../store/uiStore';
import { useVideoStore } from '../../../store/videoStore';
import { translate } from '../../../i18n';

/** How many line numbers the warning lists. */
const MAX_LISTED_LINES = 5;

/**
 * Mutation hook for importing external SRT files.
 */
export function useImportSrt() {
  const importSubtitles = useProcessingStore((s) => s.importSubtitles);
  const addToast = useUIStore((s) => s.addToast);

  const mutation = useMutation({
    mutationFn: (file: File) => api.importSrt(file),
    onSuccess: ({ subtitles: subs, skipped_lines: skipped }) => {
      // Keep the current cues: an unreadable file must not wipe the track.
      if (subs.length === 0) {
        addToast(translate('toasts.importEmpty'), 'error');
        return;
      }
      // Import into the selected track, replacing only that track's cues.
      importSubtitles(subs, useVideoStore.getState().activeTrack);
      addToast(translate('toasts.importSuccess', { count: subs.length }), 'success');
      if (skipped.length > 0) {
        const lines = skipped.slice(0, MAX_LISTED_LINES).join(', ') + (skipped.length > MAX_LISTED_LINES ? '…' : '');
        addToast(translate('toasts.importSkipped', { count: skipped.length, lines }), 'error');
      }
    },
    onError: (err: unknown) => {
      const msg = getApiErrorMessage(err, translate('toasts.importFailed'));
      addToast(msg, 'error');
    }
  });

  return { execute: mutation.mutateAsync };
}