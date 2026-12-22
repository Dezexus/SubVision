import { create } from 'zustand';
import { useBlurStore } from './blurStore';

/**
 * The three stages of the work: recognize (ROI + OCR), edit (player and
 * cue editors) and remove (blur/inpaint render).
 */
export type WorkspaceMode = 'ocr' | 'edit' | 'blur';

const useWorkspaceStore = create<{ mode: WorkspaceMode }>(() => ({ mode: 'ocr' }));

export const useWorkspaceMode = (): WorkspaceMode => useWorkspaceStore((s) => s.mode);

export const getWorkspaceMode = (): WorkspaceMode => useWorkspaceStore.getState().mode;

export function setWorkspaceMode(mode: WorkspaceMode): void {
  useWorkspaceStore.setState({ mode });
  // It may be out of date by the time the removal stage is opened again.
  useBlurStore.getState().setBlurPreviewUrl(null);
}
