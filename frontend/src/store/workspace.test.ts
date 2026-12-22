import { expect, it } from 'vitest';
import { useBlurStore } from './blurStore';
import { useVideoStore } from './videoStore';
import { getWorkspaceMode, setWorkspaceMode } from './workspace';

it('drops the blur preview with every change of the stage', () => {
  useBlurStore.getState().setBlurPreviewUrl('blob:old');
  setWorkspaceMode('edit');
  expect(getWorkspaceMode()).toBe('edit');
  expect(useBlurStore.getState().blurPreviewUrl).toBeNull();
});

it('starts a new project at the first stage', () => {
  setWorkspaceMode('blur');
  useVideoStore.getState().reset();
  expect(getWorkspaceMode()).toBe('ocr');
});
