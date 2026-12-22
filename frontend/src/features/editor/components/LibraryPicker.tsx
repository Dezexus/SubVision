import { useState } from 'react';
import { FileVideo } from 'lucide-react';
import { formatFileSize } from '../../../shared/lib';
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
  const [query, setQuery] = useState('');

  if (!data?.available) return null;

  const needle = query.trim().toLowerCase();
  const files = data.files.filter((f) => f.path.toLowerCase().includes(needle));

  return (
    <section>
      <h2 className="mb-2 font-semibold text-txt-muted">{t('welcome.library')}</h2>
      <div className="rounded-lg border border-border-main bg-bg-panel overflow-hidden">
        {data.files.length > 8 && (
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t('welcome.librarySearch')}
            aria-label={t('welcome.librarySearch')}
            className="w-full h-10 px-3.5 bg-bg-main border-b border-border-main"
          />
        )}
        <ul className="max-h-72 overflow-y-auto divide-y divide-border-main">
          {files.map((file) => (
            <li key={file.path}>
              <button
                type="button"
                disabled={disabled}
                onClick={() => onPick(file)}
                title={file.path}
                className="w-full min-h-11 flex items-center gap-3 px-3.5 text-left hover:bg-bg-hover disabled:opacity-50"
              >
                <FileVideo size={16} className="shrink-0 text-txt-muted" />
                <span className="truncate">{file.path}</span>
                <span className="ml-auto shrink-0 font-mono text-[13px] text-txt-muted">{formatFileSize(file.size)}</span>
              </button>
            </li>
          ))}
          {files.length === 0 && (
            <li className="px-3.5 py-3 text-[13px] text-txt-muted">
              {t(data.files.length === 0 ? 'welcome.libraryEmpty' : 'welcome.libraryNoMatch')}
            </li>
          )}
        </ul>
      </div>
    </section>
  );
};
