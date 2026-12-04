import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import {
  ACCESS_TOKEN_KEY,
  REFRESH_TOKEN_KEY,
  TRADER_KEY,
  USER_AVATAR_KEY,
  USER_NAME_KEY,
  useAuthStorage,
} from "./use-auth-storage";

describe("useAuthStorage", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("reads initial tokens from localStorage and updates tokens/profile/logout", () => {
    window.localStorage.setItem(ACCESS_TOKEN_KEY, "initial-acc");

    const { result } = renderHook(() => useAuthStorage());
    expect(result.current.accessToken).toBe("initial-acc");

    act(() => {
      result.current.setTokens("acc-2", "ref-2");
      result.current.setTraderKey("tr-9");
      result.current.setUserProfile({
        displayName: "alice",
        avatarUrl: "https://example.com/a.png",
      });
    });

    expect(window.localStorage.getItem(ACCESS_TOKEN_KEY)).toBe("acc-2");
    expect(window.localStorage.getItem(REFRESH_TOKEN_KEY)).toBe("ref-2");
    expect(window.localStorage.getItem(TRADER_KEY)).toBe("tr-9");
    expect(window.localStorage.getItem(USER_NAME_KEY)).toBe("alice");
    expect(window.localStorage.getItem(USER_AVATAR_KEY)).toBe("https://example.com/a.png");

    expect(result.current.accessToken).toBe("acc-2");
    expect(result.current.traderKey).toBe("tr-9");
    expect(result.current.displayName).toBe("alice");

    act(() => {
      result.current.logout();
    });

    expect(result.current.accessToken).toBeNull();
    expect(result.current.traderKey).toBeNull();
    expect(window.localStorage.getItem(ACCESS_TOKEN_KEY)).toBeNull();
    expect(window.localStorage.getItem(REFRESH_TOKEN_KEY)).toBeNull();
  });

  it("syncs when external local-storage event is dispatched (e.g. mutator token refresh)", () => {
    const { result } = renderHook(() => useAuthStorage());
    expect(result.current.accessToken).toBeNull();

    act(() => {
      window.localStorage.setItem(ACCESS_TOKEN_KEY, "refreshed-acc");
      window.dispatchEvent(new CustomEvent("local-storage"));
    });

    expect(result.current.accessToken).toBe("refreshed-acc");
  });
});
