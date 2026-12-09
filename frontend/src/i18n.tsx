// UI translation. Write English in the code: t("Start roleplay"), t("Up to {n} turns", { n: 20 }).
// Strings seen while rendering are batched to /i18n/translate (OpenAI, cached in the DB) and kept in
// localStorage, so each language is translated once and then loads instantly.
import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, auth } from "./api";

type Vars = Record<string, string | number | null | undefined>;
export type T = (s: string, vars?: Vars) => string;

const LANG_KEY = "aalai_ui_lang";
const cacheKey = (lang: string) => `aalai_i18n_${lang}`;
const fill = (s: string, vars?: Vars) => (vars ? s.replace(/\{(\w+)\}/g, (m, k) => (vars[k] ?? m) + "") : s);

interface Ctx { lang: string; setLang: (l: string) => void; t: T; translating: boolean }
const I18nCtx = createContext<Ctx>({ lang: "en-IN", setLang: () => {}, t: fill, translating: false });
export const useI18n = () => useContext(I18nCtx);
export const useT = () => useContext(I18nCtx).t;

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState(() => localStorage.getItem(LANG_KEY) || "en-IN");
  const [dict, setDict] = useState<Record<string, string>>(() => JSON.parse(localStorage.getItem(cacheKey(lang)) || "{}"));
  const [translating, setTranslating] = useState(false);
  const pending = useRef(new Set<string>());
  const asked = useRef(new Set<string>());
  const timer = useRef<number>();

  const setLang = useCallback((l: string) => {
    localStorage.setItem(LANG_KEY, l);
    asked.current.clear(); pending.current.clear();
    setDict(JSON.parse(localStorage.getItem(cacheKey(l)) || "{}"));
    setLangState(l);
    document.documentElement.lang = l.split("-")[0];
  }, []);

  const flush = useCallback(async () => {
    const strings = [...pending.current].slice(0, 400);
    strings.forEach((s) => pending.current.delete(s));
    if (!strings.length || !auth.token) return;
    setTranslating(true);
    try {
      const r = await api.post<{ language: string; strings: Record<string, string> }>("/i18n/translate", { language: lang, strings });
      if (r.language !== lang) return;
      setDict((d) => {
        const next = { ...d, ...r.strings };
        localStorage.setItem(cacheKey(lang), JSON.stringify(next));
        return next;
      });
    } catch { /* keep English */ } finally {
      setTranslating(false);
      if (pending.current.size) timer.current = window.setTimeout(flush, 50);
    }
  }, [lang]);

  const t = useCallback<T>((s, vars) => {
    if (lang.startsWith("en") || !s) return fill(s, vars);
    const hit = dict[s];
    if (hit === undefined && !asked.current.has(s)) {
      asked.current.add(s); pending.current.add(s);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(flush, 120);
    }
    return fill(hit ?? s, vars);
  }, [lang, dict, flush]);

  useEffect(() => { document.documentElement.lang = lang.split("-")[0]; }, [lang]);
  return <I18nCtx.Provider value={{ lang, setLang, t, translating }}>{children}</I18nCtx.Provider>;
}

export const NATIVE_NAMES: Record<string, string> = {
  "en-IN": "English", "hi-IN": "हिन्दी", "bn-IN": "বাংলা", "ta-IN": "தமிழ்", "te-IN": "తెలుగు", "kn-IN": "ಕನ್ನಡ",
  "ml-IN": "മലയാളം", "mr-IN": "मराठी", "gu-IN": "ગુજરાતી", "pa-IN": "ਪੰਜਾਬੀ", "od-IN": "ଓଡ଼ିଆ",
};
