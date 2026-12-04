"use client";

import * as React from "react";

import {
  AUTH_CHANGED_EVENT,
  type AuthContextValue,
  useAuthStorage,
} from "@/shared/hooks/use-auth-storage";

export { AUTH_CHANGED_EVENT };

const AuthContext = React.createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const value = useAuthStorage();
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = React.useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
