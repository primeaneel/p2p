"use client";

import * as React from "react";

interface AuthState {
  accessToken: string | null;
  traderKey: string | null;
  avatarUrl: string | null;
  displayName: string | null;
}

interface AuthContextValue extends AuthState {
  setTokens: (accessToken: string | null, refreshToken?: string | null) => void;
  setTraderKey: (key: string | null) => void;
  setUserProfile: (profile: { avatarUrl?: string | null; displayName?: string | null }) => void;
  logout: () => void;
}

const AuthContext = React.createContext<AuthContextValue | null>(null);

const listeners = new Set<() => void>();
let cachedSnapshot: AuthState = {
  accessToken: null,
  traderKey: null,
  avatarUrl: null,
  displayName: null,
};

export const AUTH_CHANGED_EVENT = "p2p-auth-changed";

function emitChange() {
  for (const listener of listeners) {
    listener();
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  if (typeof window !== "undefined") {
    window.addEventListener(AUTH_CHANGED_EVENT, listener);
    window.addEventListener("storage", listener);
  }
  return () => {
    listeners.delete(listener);
    if (typeof window !== "undefined") {
      window.removeEventListener(AUTH_CHANGED_EVENT, listener);
      window.removeEventListener("storage", listener);
    }
  };
}

function getSnapshot(): AuthState {
  if (typeof window === "undefined") {
    return cachedSnapshot;
  }
  const accessToken = window.localStorage.getItem("p2p_access_token");
  const traderKey = window.localStorage.getItem("p2p_trader_key");
  const avatarUrl = window.localStorage.getItem("p2p_user_avatar");
  const displayName = window.localStorage.getItem("p2p_user_name");
  if (
    cachedSnapshot.accessToken !== accessToken ||
    cachedSnapshot.traderKey !== traderKey ||
    cachedSnapshot.avatarUrl !== avatarUrl ||
    cachedSnapshot.displayName !== displayName
  ) {
    cachedSnapshot = { accessToken, traderKey, avatarUrl, displayName };
  }
  return cachedSnapshot;
}

const SERVER_SNAPSHOT: AuthState = {
  accessToken: null,
  traderKey: null,
  avatarUrl: null,
  displayName: null,
};

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const state = React.useSyncExternalStore(subscribe, getSnapshot, () => SERVER_SNAPSHOT);

  const setTokens = React.useCallback(
    (accessToken: string | null, refreshToken?: string | null) => {
      if (typeof window === "undefined") return;
      if (accessToken) {
        window.localStorage.setItem("p2p_access_token", accessToken);
      } else {
        window.localStorage.removeItem("p2p_access_token");
      }
      if (refreshToken) {
        window.localStorage.setItem("p2p_refresh_token", refreshToken);
      } else if (refreshToken === null) {
        window.localStorage.removeItem("p2p_refresh_token");
      }
      emitChange();
    },
    [],
  );

  const setTraderKey = React.useCallback((key: string | null) => {
    if (typeof window === "undefined") return;
    if (key) {
      window.localStorage.setItem("p2p_trader_key", key);
    } else {
      window.localStorage.removeItem("p2p_trader_key");
    }
    emitChange();
  }, []);

  const setUserProfile = React.useCallback(
    (profile: { avatarUrl?: string | null; displayName?: string | null }) => {
      if (typeof window === "undefined") return;
      if (profile.avatarUrl) {
        window.localStorage.setItem("p2p_user_avatar", profile.avatarUrl);
      } else if (profile.avatarUrl === null) {
        window.localStorage.removeItem("p2p_user_avatar");
      }
      if (profile.displayName) {
        window.localStorage.setItem("p2p_user_name", profile.displayName);
      } else if (profile.displayName === null) {
        window.localStorage.removeItem("p2p_user_name");
      }
      emitChange();
    },
    [],
  );

  const logout = React.useCallback(() => {
    if (typeof window === "undefined") return;
    window.localStorage.removeItem("p2p_access_token");
    window.localStorage.removeItem("p2p_refresh_token");
    window.localStorage.removeItem("p2p_trader_key");
    window.localStorage.removeItem("p2p_user_avatar");
    window.localStorage.removeItem("p2p_user_name");
    emitChange();
  }, []);

  const value = React.useMemo<AuthContextValue>(
    () => ({
      ...state,
      setTokens,
      setTraderKey,
      setUserProfile,
      logout,
    }),
    [state, setTokens, setTraderKey, setUserProfile, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = React.useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
