'use client';

/**
 * LocaleProvider — Tiny bilingual context (en/bn) used by the alerts
 * page and stakeholder profile. Bengali strings render in Noto Sans
 * Bengali via the lang="bn" attribute; the font is added in
 * layout.tsx. Persisted to localStorage so the choice survives a
 * page refresh.
 *
 * Only the dynamic bits of the UI are translated. The AI emits the
 * narrative in both languages already — see backend/schemas/index.ts
 * where createOrUpgrade copies both ai_explanation_en and
 * ai_explanation_bn into evidence_json.
 */

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';

export type Lang = 'en' | 'bn';

interface LocaleContextValue {
  lang: Lang;
  setLang: (l: Lang) => void;
  /** True when lang === 'bn' so consumers can short-circuit. */
  isBn: boolean;
  /** Localized label dictionary — falls back to the key when missing. */
  t: (key: string) => string;
}

const LocaleContext = createContext<LocaleContextValue | null>(null);

const STORAGE_KEY = 'aguns.lang';
const DEFAULT_LANG: Lang = 'en';

/**
 * Bilingual label dictionary. Keep flat — this is a tiny in-memory
 * lookup, not i18n. Add new keys as the UI grows.
 */
const STRINGS: Record<string, { en: string; bn: string }> = {
  'app.title': { en: 'Agun Dashboard', bn: 'অগুন ড্যাশবোর্ড' },
  'nav.admin': { en: 'Admin', bn: 'অ্যাডমিন' },
  'nav.simulate': { en: 'Simulate', bn: 'সিমুলেট' },
  'login.title': { en: 'Sign in', bn: 'সাইন ইন' },
  'login.subtitle': { en: 'Use your phone number and password.', bn: 'আপনার ফোন নম্বর ও পাসওয়ার্ড দিন।' },
  'login.demo': { en: 'Demo credentials: admin / password123', bn: 'ডেমো: admin / password123' },
  'login.button': { en: 'Sign in', bn: 'সাইন ইন' },
  'common.loading': { en: 'Loading…', bn: 'লোড হচ্ছে…' },
  'common.refresh': { en: 'Refresh', bn: 'রিফ্রেশ' },
  'common.export': { en: 'Export', bn: 'এক্সপোর্ট' },
  'common.unknown': { en: 'unknown', bn: 'অজানা' },
  'common.open': { en: 'Open', bn: 'খোলা' },
  'common.ack': { en: 'Acknowledged', bn: 'স্বীকৃত' },
  'common.esc': { en: 'Escalated', bn: 'এসকেলেটেড' },
  'common.resolved': { en: 'Resolved', bn: 'সমাধান' },
  'common.severity.low': { en: 'low', bn: 'নিম্ন' },
  'common.severity.medium': { en: 'medium', bn: 'মাঝারি' },
  'common.severity.high': { en: 'high', bn: 'উচ্চ' },
  'common.severity.critical': { en: 'critical', bn: 'গুরুতর' },
  'alerts.title': { en: 'Alerts', bn: 'সতর্কতা' },
  'alerts.empty': { en: 'No alerts — generate transactions to exercise detectors', bn: 'কোনো সতর্কতা নেই — লেনদেন তৈরি করুন' },
  'alerts.situation': { en: 'Situation', bn: 'পরিস্থিতি' },
  'alerts.evidence': { en: 'Evidence', bn: 'প্রমাণ' },
  'alerts.action': { en: 'Recommended action', bn: 'প্রস্তাবিত পদক্ষেপ' },
  'alerts.ai-recommendation': { en: 'AI recommendation', bn: 'AI পরামর্শ' },
  'alerts.workflow': { en: 'workflow', bn: 'ওয়ার্কফ্লো' },
  'alerts.scan': { en: 'Run a scan', bn: 'স্ক্যান চালান' },
  'alerts.mark-seen': { en: 'Mark seen', bn: 'দেখা হয়েছে' },
  'alerts.language.en': { en: 'EN', bn: 'EN' },
  'alerts.language.bn': { en: 'BN', bn: 'BN' },
  'stakeholders.title': { en: 'Stakeholders', bn: 'স্টেকহোল্ডার' },
  'stakeholders.role': { en: 'Role', bn: 'ভূমিকা' },
  'stakeholders.area': { en: 'Area', bn: 'এলাকা' },
  'stakeholders.phone': { en: 'Phone', bn: 'ফোন' },
  'stakeholders.add': { en: 'Add stakeholder', bn: 'স্টেকহোল্ডার যোগ' },
  'metrics.title': { en: 'System metrics', bn: 'সিস্টেম মেট্রিক্স' },
  'metrics.detector-volume': { en: 'Alert volume by detector', bn: 'ডিটেক্টর অনুযায়ী সতর্কতা' },
  'metrics.fpr': { en: 'False-positive rate', bn: 'ফলস পজিটিভ হার' },
  'metrics.coverage': { en: 'Explanation coverage', bn: 'ব্যাখ্যা কভারেজ' },
  'metrics.latency': { en: 'API latency', bn: 'API লেটেন্সি' },
  'metrics.subtitle': { en: '§12 evidence for the judges — every chart is computed from live backend state.', bn: 'বিচারকদের জন্য §12 প্রমাণ — প্রতিটি চার্ট লাইভ ডেটা থেকে।' },
  'data-quality.title': { en: 'Data quality', bn: 'ডেটা মান' },
  'data-quality.freshness': { en: 'Feed freshness', bn: 'ফিড ফ্রেশনেস' },
  'data-quality.conflicts': { en: 'Balance conflicts', bn: 'ব্যালেন্স দ্বন্দ্ব' },
  'data-quality.low-confidence': { en: 'Low-confidence: all AI outputs should be reviewed with extra caution.', bn: 'নিম্ন আত্মবিশ্বাস: সব AI আউটপুট সতর্কতার সাথে পর্যালোচনা করুন।' },
  'scenarios.title': { en: 'Demo walkthrough', bn: 'ডেমো ওয়াকথ্রু' },
  'scenarios.subtitle': { en: 'Pick one of the §11 scenarios to step through the system end-to-end.', bn: '§11 সিনারিওগুলোর মধ্যে একটি বেছে নিন।' },
};

export function LocaleProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(DEFAULT_LANG);

  // Hydrate from localStorage after mount (avoids SSR mismatch).
  useEffect(() => {
    try {
      const stored = window.localStorage.getItem(STORAGE_KEY);
      if (stored === 'en' || stored === 'bn') {
        setLangState(stored);
      }
    } catch {
      // ignore — SSR or disabled storage
    }
  }, []);

  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    try {
      window.localStorage.setItem(STORAGE_KEY, l);
    } catch {
      // ignore
    }
  }, []);

  const t = useCallback(
    (key: string): string => {
      const entry = STRINGS[key];
      if (!entry) return key;
      return entry[lang] ?? entry.en ?? key;
    },
    [lang],
  );

  return (
    <LocaleContext.Provider value={{ lang, setLang, isBn: lang === 'bn', t }}>
      {children}
    </LocaleContext.Provider>
  );
}

export function useLocale(): LocaleContextValue {
  const ctx = useContext(LocaleContext);
  if (!ctx) {
    // Provider missing — fall back to defaults so consumers don't
    // throw during e.g. server-side rendering. Most pages wrap in
    // <LocaleProvider> via <Providers>, so this is only hit in tests.
    return {
      lang: DEFAULT_LANG,
      setLang: () => {},
      isBn: false,
      t: (k: string) => STRINGS[k]?.en ?? k,
    };
  }
  return ctx;
}
