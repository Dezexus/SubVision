import { useState } from 'react';
import { useVideoStore } from '../store/videoStore';
import { useProcessingStore } from '../store/processingStore';
import { Button, ConfirmDialog } from '../shared/ui';
import { useTranslation } from '../i18n';

/** Deletes the video on the server and resets the project, after a confirmation dialog. */
export const NewProjectButton = () => {
  const { t } = useTranslation();
  const resetProject = useVideoStore((s) => s.resetProject);
  const isProcessing = useProcessingStore((s) => s.isProcessing);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  const confirm = async () => {
    setBusy(true);
    try {
      await resetProject();
    } finally {
      setBusy(false);
      setOpen(false);
    }
  };

  return (
    <>
      <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>{t('project.new')}</Button>
      <ConfirmDialog
        open={open}
        title={t('project.confirmTitle')}
        description={t('project.confirmText')}
        note={isProcessing ? t('project.busyNote') : undefined}
        confirmLabel={t('project.confirm')}
        cancelLabel={t('common.cancel')}
        onConfirm={confirm}
        onCancel={() => setOpen(false)}
        busy={busy}
      />
    </>
  );
};
