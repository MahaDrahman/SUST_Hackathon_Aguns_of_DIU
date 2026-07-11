'use client';

import { useLocale, type Locale } from '@/lib/locale-context';

const OPTIONS: Array<{ key: Locale; label: string }> = [
  { key: 'en', label: 'EN' },
  { key: 'bn', label: 'বাং' },
  { key: 'banglish', label: 'Bgl' },
];

export function LocaleToggle() {
  const { locale, setLocale } = useLocale();
  return (
    <div className="flex border rounded-lg overflow-hidden text-xs">
      {OPTIONS.map(o => (
        <button
          key={o.key}
          onClick={() => setLocale(o.key)}
          className={`px-2 py-1 ${locale === o.key ? 'bg-blue-600 text-white' : 'bg-white text-zinc-700 hover:bg-zinc-50'}`}
          aria-pressed={locale === o.key}
          title={o.key}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}