import { createContext, useContext, useEffect, useState, ReactNode } from "react";
import { api, auth, Meta, User } from "./api";

interface Ctx { user: User | null; meta: Meta | null; loading: boolean; login: (t: string, u: User) => void; logout: () => void }
const AppCtx = createContext<Ctx>(null!);
export const useApp = () => useContext(AppCtx);

export function AppProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!auth.token) { setLoading(false); return; }
    api.get<User>("/auth/me").then(setUser).catch(() => auth.clear()).finally(() => setLoading(false));
  }, []);
  useEffect(() => { if (user) api.get<Meta>("/scenarios/meta").then(setMeta).catch(() => {}); }, [user]);

  return (
    <AppCtx.Provider value={{
      user, meta, loading,
      login: (t, u) => { auth.set(t); setUser(u); },
      logout: () => { auth.clear(); setUser(null); },
    }}>{children}</AppCtx.Provider>
  );
}
