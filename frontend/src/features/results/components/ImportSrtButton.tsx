import { useRef, type ReactNode } from 'react';
import { Upload } from 'lucide-react';
import { IconButton, LinkButton } from '../../../shared/ui';
import { useImportSrt } from '../mutations/useImportSrt';

interface Props {
  label: string;
  /** Text link instead of an icon. */
  children?: ReactNode;
  disabled?: boolean;
  onImported?: () => void;
}

/** Imports an SRT file into the current track, replacing its cues. */
export const ImportSrtButton = ({ label, children, disabled, onImported }: Props) => {
  const inputRef = useRef<HTMLInputElement>(null);
  const { execute } = useImportSrt();

  const handleFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    try {
      const { subtitles } = await execute(file);
      if (subtitles.length > 0) onImported?.();
    } catch {
      // The mutation has already shown the error.
    }
  };

  const open = () => inputRef.current?.click();
  return (
    <>
      {children
        ? <LinkButton title={label} disabled={disabled} onClick={open}>{children}</LinkButton>
        : <IconButton label={label} disabled={disabled} onClick={open}><Upload size={16} /></IconButton>}
      <input ref={inputRef} type="file" accept=".srt" className="hidden" onChange={(e) => void handleFile(e)} />
    </>
  );
};
