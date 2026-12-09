import { createContext, useContext, useEffect, useState, ReactNode } from "react";
import { api, auth, Meta, User } from "./api";
import { useI18n } from "./i18n";

interface Ctx {
  user: User | null; meta: Meta | null; loading: boolean; login: (t: string, u: User) => void; logout: () => void;
  setLanguage: (lang: string) => Promise<void>;
}
const AppCtx = createContext<Ctx>(null!);
export const useApp = () => useContext(AppCtx);

export function AppProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [loading, setLoading] = useState(true);
  const { setLang } = useI18n();

  useEffect(() => {
    if (!auth.token) { setLoading(false); return; }
    api.get<User>("/auth/me").then(setUser).catch(() => auth.clear()).finally(() => setLoading(false));
  }, []);
  useEffect(() => { if (user) api.get<Meta>("/scenarios/meta").then(setMeta).catch(() => {}); }, [user?.id]);
  // The learner's language drives the interface, the coach and the feedback report.
  useEffect(() => { if (user?.preferred_language) setLang(user.preferred_language); }, [user?.preferred_language, setLang]);

  const setLanguage = async (lang: string) => {
    setLang(lang);
    if (user) setUser(await api.patch<User>("/auth/me", { preferred_language: lang }));
  };

  return (
    <AppCtx.Provider value={{
      user, meta, loading,
      login: (t, u) => { auth.set(t); setUser(u); },
      logout: () => { auth.clear(); setUser(null); },
      setLanguage,
    }}>{children}</AppCtx.Provider>
  );
}
