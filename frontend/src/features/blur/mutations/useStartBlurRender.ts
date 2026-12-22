import { useStartJob } from '../../../hooks/useStartJob';
import { api } from '../../../shared/api';
import { useProcessingStore } from '../../../store/processingStore';
import type { RenderConfig } from '../../../types';

/** Starts the render of the video without its subtitles. */
export const useStartBlurRender = (totalFrames: number) => useStartJob<RenderConfig>({
  request: api.renderBlurVideo,
  failedKey: 'toasts.renderStartFailed',
  onStart: () => {
    const store = useProcessingStore.getState();
    store.updateProgress(0, totalFrames);
    // Drop the previous result so Stop stays available during the new render.
    store.setRenderedVideoUrl(null);
  },
});
