import React, { useState } from 'react';
import { Upload, AlertCircle, Loader2, X } from 'lucide-react';
import { cn } from '../../../shared/lib';
import { UploadCancelledError, useUploadVideo } from '../mutations/useUploadVideo';
import { formatExtensions, useVideoExtensions } from '../queries/useAllowedExtensionsQuery';
import { LibraryPicker } from './LibraryPicker';
import type { LibraryFile } from '../../../types';
import { Button } from '../../../shared/ui';
import { useTranslation } from '../../../i18n';

export const WelcomeScreen = () => {
  const { t } = useTranslation();
  const exts = useVideoExtensions();
  const { execute, cancel, isLoading, progress } = useUploadVideo();
  const [isDragging, setIsDragging] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const acceptString = `video/*,${exts.join(',')}`;
  const displayExts = formatExtensions(exts);

  const handleFile = async (file: File | LibraryFile) => {
    setErrorMsg(null);
    try {
      await execute(file);
    } catch (err: unknown) {
      if (err instanceof UploadCancelledError) return;
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer.files?.[0]) {
      void handleFile(e.dataTransfer.files[0]);
    }
  };

  const onDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const onDragLeave = () => setIsDragging(false);

  const onFileInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files?.[0]) {
      void handleFile(e.target.files[0]);
    }
  };

  const dropTitle = isLoading
    ? (progress === 100 ? t('welcome.processing') : t('welcome.uploading', { progress }))
    : t('welcome.dropTitle');

  return (
    <div className="h-full overflow-y-auto grid place-items-center p-6" onDrop={onDrop} onDragOver={onDragOver} onDragLeave={onDragLeave}>
      <div className="animate-rise-in w-full max-w-[640px] flex flex-col gap-5">
        <div>
          <h1 className="text-[26px] font-semibold leading-tight">{t('welcome.title')}</h1>
          <p className="mt-1.5 text-txt-muted">{t('welcome.subtitle')}</p>
        </div>

        <label
          className={cn(
            'relative flex flex-col items-center gap-2 px-5 py-10 rounded-lg border-[1.5px] border-dashed text-center transition-colors focus-within:outline-2 focus-within:outline-brand-400',
            isLoading ? 'cursor-wait' : 'cursor-pointer hover:border-brand-500 hover:bg-brand-500/15',
            isDragging ? 'border-brand-500 bg-brand-500/15' : 'border-border-strong bg-bg-panel',
            errorMsg && 'border-danger',
          )}
        >
          <input type="file" accept={acceptString} className="sr-only" disabled={isLoading} onChange={onFileInputChange} />
          {isLoading ? <Loader2 size={28} className="animate-spin text-brand-500" /> : <Upload size={28} className="text-brand-500" />}
          <span className="font-semibold">{dropTitle}</span>
          {!isLoading && <span className="text-[13px] text-txt-muted">{displayExts}</span>}
          {isLoading && progress < 100 && (
            <>
              <span className="w-full max-w-xs h-1.5 rounded-full bg-border-main overflow-hidden">
                <span className="block h-full bg-brand-500" style={{ width: `${progress}%` }} />
              </span>
              <Button
                variant="secondary"
                size="sm"
                icon={<X size={14} />}
                onClick={(e) => {
                  e.preventDefault();
                  cancel();
                }}
              >
                {t('welcome.cancelUpload')}
              </Button>
            </>
          )}
          {errorMsg && (
            <span role="alert" className="flex items-center gap-1.5 text-[13px] text-danger">
              <AlertCircle size={15} />
              {errorMsg}
            </span>
          )}
        </label>

        <LibraryPicker disabled={isLoading} onPick={(file) => void handleFile(file)} />
      </div>
    </div>
  );
};
