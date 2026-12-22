import { useEffect, useRef } from 'react';
import { SettingsPanel } from './features/settings';
import { EditorPanel, WelcomeScreen } from './features/editor';
import { ResultsPanel } from './features/results';
import { BlurControlPanel } from './features/blur';
import { ResizeHandle, ToastContainer } from './shared/ui';
import { ErrorBoundary } from './components/ErrorBoundary';
import { LanguageSwitcher } from './components/LanguageSwitcher';
import { NewProjectButton } from './components/NewProjectButton';
import { SessionRecoveryModal } from './components/SessionRecoveryModal';
import { ShortcutsButton } from './components/ShortcutsButton';
import { StageStepper } from './components/StageStepper';
import { useVideoStore } from './store/videoStore';
import { useProcessingStore } from './store/processingStore';
import { useLayoutStore } from './store/layoutStore';
import { setWorkspaceMode, useWorkspaceMode } from './store/workspace';
import { useProcessingSocket } from './hooks/useProcessingSocket';
import { isLetterKey, useGlobalKeydown } from './shared/lib';
import { useTranslation } from './i18n';

const STAGE_PANELS = { ocr: SettingsPanel, edit: ResultsPanel, blur: BlurControlPanel };

/**
 * Header with the stages, the frame and timeline in the center, and one side
 * panel that belongs to the current stage.
 */
function App() {
  const { t } = useTranslation();
  const initializeClientId = useVideoStore((s) => s.initializeClientId);
  const restoreVideoState = useVideoStore((s) => s.restoreVideoState);
  const clientId = useVideoStore((s) => s.clientId);
  const metadata = useVideoStore((s) => s.metadata);

  const undo = useProcessingStore((s) => s.undo);
  const redo = useProcessingStore((s) => s.redo);
  const restoreFromStorage = useProcessingStore((s) => s.restoreFromStorage);
  const activeOcrJobId = useProcessingStore((s) => s.activeOcrJobId);
  const activeBlurJobId = useProcessingStore((s) => s.activeBlurJobId);

  const mode = useWorkspaceMode();
  const sideWidth = useLayoutStore((s) => s.sideWidth);
  const setSideWidth = useLayoutStore((s) => s.setSideWidth);
  const dragBase = useRef(0);

  useEffect(() => {
    const id = initializeClientId();
    if (id) {
      restoreFromStorage();
      restoreVideoState();
    }
  }, [initializeClientId, restoreFromStorage, restoreVideoState]);

  useProcessingSocket(clientId);

  // A running job is shown on its own stage, also when it is picked up after a reload.
  useEffect(() => {
    if (activeBlurJobId) setWorkspaceMode('blur');
    else if (activeOcrJobId) setWorkspaceMode('ocr');
  }, [activeOcrJobId, activeBlurJobId]);

  useGlobalKeydown((e) => {
    if (!(e.ctrlKey || e.metaKey)) return;
    if (isLetterKey(e, 'z')) {
      e.preventDefault();
      if (e.shiftKey) redo();
      else undo();
    } else if (isLetterKey(e, 'y')) {
      e.preventDefault();
      redo();
    }
  });

  const StagePanel = STAGE_PANELS[mode];

  return (
    <div className="h-screen flex flex-col overflow-hidden bg-bg-main text-sm text-txt-main">
      {clientId && <SessionRecoveryModal />}
      <header className="shrink-0 h-14 grid grid-cols-[1fr_auto_1fr] items-center gap-4 px-4 border-b border-border-main bg-bg-panel">
        <div className="min-w-0 flex items-baseline gap-4">
          <span className="font-bold">SubVision</span>
          {metadata && (
            <span className="truncate text-[13px] text-txt-muted" title={metadata.original_filename}>{metadata.original_filename || metadata.filename}</span>
          )}
        </div>
        {metadata ? <StageStepper /> : <span />}
        <div className="flex justify-end items-center gap-1">
          <LanguageSwitcher />
          <ShortcutsButton />
          {metadata && <NewProjectButton />}
        </div>
      </header>

      {metadata ? (
        <div className="flex-1 min-h-0 flex">
          <main className="flex-1 min-w-0">
            <ErrorBoundary>
              <EditorPanel />
            </ErrorBoundary>
          </main>
          <ResizeHandle
            orientation="vertical"
            className="-mr-1 z-20 opacity-0 hover:opacity-100 focus-visible:opacity-100"
            label={t('layout.resizePanel')}
            onResizeStart={() => { dragBase.current = useLayoutStore.getState().sideWidth; }}
            // The panel grows when the handle moves left.
            onResize={(delta) => setSideWidth(dragBase.current - delta)}
          />
          <aside className="shrink-0 border-l border-border-main bg-bg-panel" style={{ width: sideWidth }}>
            <ErrorBoundary key={mode}>
              <StagePanel />
            </ErrorBoundary>
          </aside>
        </div>
      ) : (
        <main className="flex-1 min-h-0">
          <WelcomeScreen />
        </main>
      )}
      <ToastContainer />
    </div>
  );
}

export default App;
