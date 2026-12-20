import { useState } from 'react';
import { ChevronDown, FileVideo, FolderOpen } from 'lucide-react';
import { cn, formatFileSize } from '../../../shared/lib';
import { useTranslation } from '../../../i18n';
import type { LibraryFile } from '../../../types';
import { useLibraryQuery } from '../queries/useLibraryQuery';

interface LibraryPickerProps {
  disabled: boolean;
  onPick: (file: LibraryFile) => void;
}

/** Opens a video from the folder mounted on the server, without an upload. Hidden if there is no folder. */
export const LibraryPicker = ({ disabled, onPick }: LibraryPickerProps) => {
  const { t } = useTranslation();
  const { data } = useLibraryQuery();
  const [isOpen, setIsOpen] = useState(false);
  const [query, setQuery] = useState('');

  if (!data?.available) return null;

  const needle = query.trim().toLowerCase();
  const files = data.files.filter((f) => f.path.toLowerCase().includes(needle));

  return (
    <div className="animate-rise-in w-full mt-4 rounded-lg border border-border-main bg-bg-panel overflow-hidden">
      <button
        type="button"
        aria-expanded={isOpen}
        onClick={() => setIsOpen(!isOpen)}
        className="w-full flex items-center gap-2 px-4 py-2.5 text-sm font-medium text-txt-main hover:bg-bg-hover transition-colors cursor-pointer"
      >
        <FolderOpen size={16} className="text-brand-500" />
        {t('welcome.library')}
        <span className="text-xs text-txt-subtle">{data.files.length}</span>
        <ChevronDown size={16} className={cn('ml-auto text-txt-subtle transition-transform', isOpen && 'rotate-180')} />
      </button>
      {isOpen && (
        <div className="border-t border-border-main">
          {data.files.length > 8 && (
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('welcome.librarySearch')}
              aria-label={t('welcome.librarySearch')}
              className="w-full px-4 py-2 text-xs bg-bg-input text-txt-main border-b border-border-main outline-none"
            />
          )}
          <ul className="max-h-48 overflow-y-auto">
            {files.map((file) => (
              <li key={file.path}>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onPick(file)}
                  title={file.path}
                  className="w-full flex items-center gap-2 px-4 py-2 text-xs text-left text-txt-muted hover:bg-bg-hover hover:text-txt-main transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-wait"
                >
                  <FileVideo size={14} className="shrink-0" />
                  <span className="truncate">{file.path}</span>
                  <span className="ml-auto shrink-0 text-txt-subtle">{formatFileSize(file.size)}</span>
                </button>
              </li>
            ))}
            {files.length === 0 && (
              <li className="px-4 py-3 text-xs text-txt-subtle">
                {t(data.files.length === 0 ? 'welcome.libraryEmpty' : 'welcome.libraryNoMatch')}
              </li>
            )}
          </ul>
        </div>
      )}
    </div>
  );
};
