import { create } from "zustand";
import { api, clearTokens, getToken, setTokens } from "../lib/api";
import type { User } from "../lib/types";

interface AuthState {
  user: User | null;
  loading: boolean;
  init: () => Promise<void>;
  login: (username: string, password: string) => Promise<void>;
  register: (username: string, password: string, email?: string) => Promise<void>;
  logout: () => void;
}

export const useAuth = create<AuthState>((set) => ({
  user: null,
  loading: true,
  init: async () => {
    if (!getToken()) {
      set({ user: null, loading: false });
      return;
    }
    try {
      const user = await api.me();
      set({ user, loading: false });
    } catch {
      clearTokens();
      set({ user: null, loading: false });
    }
  },
  login: async (username, password) => {
    const tokens = await api.login(username, password);
    setTokens(tokens.access_token, tokens.refresh_token);
    const user = await api.me();
    set({ user });
  },
  register: async (username, password, email) => {
    const tokens = await api.register(username, password, email);
    setTokens(tokens.access_token, tokens.refresh_token);
    const user = await api.me();
    set({ user });
  },
  logout: () => {
    clearTokens();
    set({ user: null });
  },
}));
