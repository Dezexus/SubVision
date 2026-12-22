import { Languages } from 'lucide-react';
import { Button } from '../shared/ui';
import { useTranslation } from '../i18n';

/** Switches between Russian and English; the label is the language it switches to. */
export const LanguageSwitcher = () => {
  const { locale, setLocale } = useTranslation();
  const next = locale === 'ru' ? 'en' : 'ru';
  const name = next === 'ru' ? 'Русский' : 'English';
  return (
    <Button variant="ghost" size="sm" lang={next} title={name} aria-label={name} icon={<Languages size={16} />} onClick={() => setLocale(next)}>
      {next.toUpperCase()}
    </Button>
  );
};
