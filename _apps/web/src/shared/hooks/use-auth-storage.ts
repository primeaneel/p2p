"use client";

import * as React from "react";
import { useLocalStorage } from "usehooks-ts";

export const AUTH_CHANGED_EVENT = "p2p-auth-changed";

export const ACCESS_TOKEN_KEY = "p2p_access_token";
export const REFRESH_TOKEN_KEY = "p2p_refresh_token";
export const TRADER_KEY = "p2p_trader_key";
export const USER_AVATAR_KEY = "p2p_user_avatar";
export const USER_NAME_KEY = "p2p_user_name";

// Raw string serialization keeps localStorage values plain strings for mutator.ts compatibility.
const RAW_STRING_OPTIONS = {
  initializeWithValue: false,
  serializer: (value: string | null) => value ?? "",
  deserializer: (value: string) => value || null,
};

export interface AuthState {
  accessToken: string | null;
  traderKey: string | null;
  avatarUrl: string | null;
  displayName: string | null;
}

export interface AuthContextValue extends AuthState {
  setTokens: (accessToken: string | null, refreshToken?: string | null) => void;
  setTraderKey: (key: string | null) => void;
  setUserProfile: (profile: { avatarUrl?: string | null; displayName?: string | null }) => void;
  logout: () => void;
}

function emitAuthChanged() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(AUTH_CHANGED_EVENT));
  }
}

/** Manage persisted auth tokens, trader key, and user profile in localStorage via usehooks-ts. */
export function useAuthStorage(): AuthContextValue {
  const [accessToken, setAccessTokenValue, removeAccessToken] = useLocalStorage<string | null>(
    ACCESS_TOKEN_KEY,
    null,
    RAW_STRING_OPTIONS,
  );
  const [, setRefreshTokenValue, removeRefreshToken] = useLocalStorage<string | null>(
    REFRESH_TOKEN_KEY,
    null,
    RAW_STRING_OPTIONS,
  );
  const [traderKey, setTraderKeyValue, removeTraderKey] = useLocalStorage<string | null>(
    TRADER_KEY,
    null,
    RAW_STRING_OPTIONS,
  );
  const [avatarUrl, setAvatarUrlValue, removeAvatarUrl] = useLocalStorage<string | null>(
    USER_AVATAR_KEY,
    null,
    RAW_STRING_OPTIONS,
  );
  const [displayName, setDisplayNameValue, removeDisplayName] = useLocalStorage<string | null>(
    USER_NAME_KEY,
    null,
    RAW_STRING_OPTIONS,
  );

  const setTokens = React.useCallback(
    (nextAccessToken: string | null, nextRefreshToken?: string | null) => {
      if (nextAccessToken) {
        setAccessTokenValue(nextAccessToken);
      } else {
        removeAccessToken();
      }
      if (nextRefreshToken) {
        setRefreshTokenValue(nextRefreshToken);
      } else if (nextRefreshToken === null) {
        removeRefreshToken();
      }
      emitAuthChanged();
    },
    [removeAccessToken, removeRefreshToken, setAccessTokenValue, setRefreshTokenValue],
  );

  const setTraderKey = React.useCallback(
    (key: string | null) => {
      if (key) {
        setTraderKeyValue(key);
      } else {
        removeTraderKey();
      }
      emitAuthChanged();
    },
    [removeTraderKey, setTraderKeyValue],
  );

  const setUserProfile = React.useCallback(
    (profile: { avatarUrl?: string | null; displayName?: string | null }) => {
      if (profile.avatarUrl) {
        setAvatarUrlValue(profile.avatarUrl);
      } else if (profile.avatarUrl === null) {
        removeAvatarUrl();
      }
      if (profile.displayName) {
        setDisplayNameValue(profile.displayName);
      } else if (profile.displayName === null) {
        removeDisplayName();
      }
      emitAuthChanged();
    },
    [removeAvatarUrl, removeDisplayName, setAvatarUrlValue, setDisplayNameValue],
  );

  const logout = React.useCallback(() => {
    removeAccessToken();
    removeRefreshToken();
    removeTraderKey();
    removeAvatarUrl();
    removeDisplayName();
    emitAuthChanged();
  }, [removeAccessToken, removeAvatarUrl, removeDisplayName, removeRefreshToken, removeTraderKey]);

  return React.useMemo<AuthContextValue>(
    () => ({
      accessToken,
      traderKey,
      avatarUrl,
      displayName,
      setTokens,
      setTraderKey,
      setUserProfile,
      logout,
    }),
    [
      accessToken,
      avatarUrl,
      displayName,
      logout,
      setTokens,
      setTraderKey,
      setUserProfile,
      traderKey,
    ],
  );
}
