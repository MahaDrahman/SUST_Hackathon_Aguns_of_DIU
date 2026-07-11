'use client';

import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';

export type Locale = 'en' | 'bn' | 'banglish';

const STORAGE_KEY = 'agun_locale';
const CHANGE_EVENT = 'agun-locale-change';

interface LocaleState {
  locale: Locale;
  setLocale: (l: Locale) => void;
}

const LocaleContext = createContext<LocaleState | null>(null);

function isLocale(v: string | null): v is Locale {
  return v === 'en' || v === 'bn' || v === 'banglish';
}

export function LocaleProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>('en');

  useEffect(() => {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (isLocale(saved)) setLocaleState(saved);
    const handler = () => {
      const v = localStorage.getItem(STORAGE_KEY);
      if (isLocale(v)) setLocaleState(v);
    };
    window.addEventListener(CHANGE_EVENT, handler);
    window.addEventListener('storage', handler);
    return () => {
      window.removeEventListener(CHANGE_EVENT, handler);
      window.removeEventListener('storage', handler);
    };
  }, []);

  const setLocale = (l: Locale) => {
    localStorage.setItem(STORAGE_KEY, l);
    window.dispatchEvent(new Event(CHANGE_EVENT));
    setLocaleState(l);
  };

  return <LocaleContext.Provider value={{ locale, setLocale }}>{children}</LocaleContext.Provider>;
}

export function useLocale() {
  const ctx = useContext(LocaleContext);
  if (!ctx) throw new Error('useLocale must be used within LocaleProvider');
  return ctx;
}

/** Picks the matching explanation key from an alert row. */
export function pickExplanation(alert: any, locale: Locale): string {
  if (!alert) return '';
  return alert[`explanation_${locale}`] || alert.explanation_en || alert.recommended_action || '';
}