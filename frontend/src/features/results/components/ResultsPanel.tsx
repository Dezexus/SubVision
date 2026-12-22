import { ArrowRight, Download, Plus, Redo2, Undo2 } from 'lucide-react';
import { Button, IconButton, LinkButton, SidePanel } from '../../../shared/ui';
import { SubtitleList } from '../../subtitles';
import { useVideoStore } from '../../../store/videoStore';
import { useProcessingStore } from '../../../store/processingStore';
import { setWorkspaceMode } from '../../../store/workspace';
import { useExportSrt } from '../mutations/useExportSrt';
import { ImportSrtButton } from './ImportSrtButton';
import { countTracks, cueFrame, subtitleAt, trackColor, trackOf } from '../../../shared/lib';
import { useTrackLabel } from '../../../hooks/useTrackLabel';
import { useAddCue } from '../../../hooks/useAddCue';
import { useTranslation } from '../../../i18n';

/** Editing stage: the cues of the current track. */
export const ResultsPanel = () => {
  const { t } = useTranslation();
  const label = useTrackLabel();
  const subtitles = useProcessingStore((s) => s.subtitles);
  const canUndo = useProcessingStore((s) => s.pastSubtitles.length > 0);
  const canRedo = useProcessingStore((s) => s.futureSubtitles.length > 0);
  const undo = useProcessingStore((s) => s.undo);
  const redo = useProcessingStore((s) => s.redo);
  const regionCount = useVideoStore((s) => s.rois.length);
  const activeTrack = useVideoStore((s) => s.activeTrack);
  const { execute: exportSrt } = useExportSrt();
  const addCue = useAddCue();

  const trackCount = countTracks(regionCount, subtitles);
  const track = Math.min(activeTrack, trackCount - 1);
  const count = subtitles.filter((s) => trackOf(s) === track).length;
  const tracksWithCues = new Set(subtitles.map(trackOf)).size;

  // Zones are placed over text, so open the stage on a frame that has some.
  const goToRemoval = () => {
    const { metadata, currentFrameIndex, setCurrentFrame } = useVideoStore.getState();
    if (metadata && !subtitleAt(subtitles, currentFrameIndex / metadata.fps, track)) {
      const first = subtitles.find((s) => trackOf(s) === track) ?? subtitles[0];
      setCurrentFrame(cueFrame(first, metadata.fps));
    }
    setWorkspaceMode('blur');
  };

  return (
    <SidePanel
      title={t('subtitles.title')}
      scroll={false}
      aside={(
        <span className="min-w-0 flex items-center gap-2 text-[13px] text-txt-muted">
          <span className="font-mono">{count}</span>
          {trackCount > 1 && (
            <>
              <span className={`w-2 h-2 rounded-full shrink-0 ${trackColor(track).bg}`} aria-hidden />
              <span className="truncate">{label(track)}</span>
            </>
          )}
        </span>
      )}
      actions={(
        <>
          <IconButton label={t('subtitles.add')} onClick={() => addCue(track, useVideoStore.getState().currentFrameIndex)}><Plus size={17} /></IconButton>
          <ImportSrtButton label={t('subtitles.importInto', { name: label(track) })} />
          <IconButton label={t('subtitles.undo')} disabled={!canUndo} onClick={undo}><Undo2 size={16} /></IconButton>
          <IconButton label={t('subtitles.redo')} disabled={!canRedo} onClick={redo}><Redo2 size={16} /></IconButton>
        </>
      )}
      footer={(
        <>
          <Button disabled={subtitles.length === 0} onClick={goToRemoval}>
            {t('subtitles.next')}<ArrowRight size={16} aria-hidden />
          </Button>
          <Button variant="secondary" icon={<Download size={16} />} disabled={count === 0} onClick={() => exportSrt(track)}>
            <span className="truncate">{trackCount > 1 ? t('subtitles.exportTrack', { name: label(track) }) : t('subtitles.export')}</span>
          </Button>
          {tracksWithCues > 1 && (
            <div className="flex justify-center">
              <LinkButton onClick={() => exportSrt()}>{t('subtitles.exportAll', { count: tracksWithCues })}</LinkButton>
            </div>
          )}
        </>
      )}
    >
      <SubtitleList />
    </SidePanel>
  );
};
