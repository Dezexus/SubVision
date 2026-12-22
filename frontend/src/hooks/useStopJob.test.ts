import { beforeEach, expect, it, vi } from 'vitest';
import { api } from '../shared/api';
import { useProcessingStore } from '../store/processingStore';
import { stopActiveJob } from './useStopJob';

const store = () => useProcessingStore.getState();

beforeEach(() => {
  vi.restoreAllMocks();
  store().reset();
  store().setProcessing(true);
});

it.each([
  ['ocr_client_0000000a', () => store().setActiveOcrJobId('ocr_client_0000000a')],
  ['blur_client_0000000b', () => store().setActiveBlurJobId('blur_client_0000000b')],
])('stops %s and frees its slot, even if the request fails', async (jobId, start) => {
  start();
  const stop = vi.spyOn(api, 'stopProcessing').mockRejectedValue(new Error('offline'));
  await expect(stopActiveJob()).rejects.toThrow('offline');
  expect(stop).toHaveBeenCalledWith(jobId);
  expect(store()).toMatchObject({ isProcessing: false, stoppedJobId: jobId, activeOcrJobId: null, activeBlurJobId: null });
});

it('leaves a job alone that was started while the stop was on its way', async () => {
  store().setActiveOcrJobId('ocr_client_0000000a');
  vi.spyOn(api, 'stopProcessing').mockImplementation(async () => store().setActiveOcrJobId('ocr_client_0000000c'));
  await stopActiveJob();
  expect(store().activeOcrJobId).toBe('ocr_client_0000000c');
});
