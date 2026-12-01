import axios from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AXIOS_INSTANCE } from "./mutator";

describe("AXIOS_INSTANCE auth, idempotency, and refresh interceptors", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.restoreAllMocks();
  });

  it("attaches Authorization, X-Trader-Key, and Idempotency-Key for mutating requests", async () => {
    window.localStorage.setItem("p2p_access_token", "acc-123");
    window.localStorage.setItem("p2p_trader_key", "tr-456");

    const adapter = vi.fn(async (config) => ({
      data: { ok: true },
      status: 200,
      statusText: "OK",
      headers: {},
      config,
    }));

    await AXIOS_INSTANCE.post("/v1/user/orders/create", { amount_rub: "1000" }, { adapter });

    expect(adapter).toHaveBeenCalledTimes(1);
    const reqConfig = adapter.mock.calls[0][0];
    expect(reqConfig.headers.Authorization).toBe("Bearer acc-123");
    expect(reqConfig.headers["X-Trader-Key"]).toBe("tr-456");
    expect(reqConfig.headers["Idempotency-Key"]).toBeTruthy();

    await AXIOS_INSTANCE.get("/v1/user/orders", { adapter });
    const getConfig = adapter.mock.calls[1][0];
    expect(getConfig.headers["Idempotency-Key"]).toBeUndefined();
  });

  it("refreshes access token on 401, deduplicates concurrent refreshes, and retries", async () => {
    window.localStorage.setItem("p2p_access_token", "expired-token");
    window.localStorage.setItem("p2p_refresh_token", "refresh-1");

    const authEvents: Event[] = [];
    window.addEventListener("p2p-auth-changed", (e) => authEvents.push(e));

    const postSpy = vi.spyOn(axios, "post").mockResolvedValueOnce({
      data: {
        access_token: "fresh-token",
        refresh_token: "refresh-2",
      },
    });

    const adapter = vi.fn(async (config) => {
      if (config.headers.Authorization === "Bearer expired-token") {
        throw {
          isAxiosError: true,
          config,
          response: { status: 401, data: { detail: "expired" } },
        };
      }
      return {
        data: { ok: true },
        status: 200,
        statusText: "OK",
        headers: {},
        config,
      };
    });

    const [res1, res2] = await Promise.all([
      AXIOS_INSTANCE.get("/v1/wallet/balances", { adapter }),
      AXIOS_INSTANCE.get("/v1/user/orders", { adapter }),
    ]);

    expect(res1.data).toEqual({ ok: true });
    expect(res2.data).toEqual({ ok: true });
    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(postSpy).toHaveBeenCalledWith(
      expect.stringContaining("/v1/auth/refresh"),
      undefined,
      expect.objectContaining({
        headers: expect.objectContaining({ "X-Refresh-Token": "refresh-1" }),
      }),
    );
    expect(window.localStorage.getItem("p2p_access_token")).toBe("fresh-token");
    expect(window.localStorage.getItem("p2p_refresh_token")).toBe("refresh-2");
    expect(authEvents.length).toBeGreaterThanOrEqual(1);
  });

  it("clears stored tokens when refresh fails and skips refresh on /v1/auth/login", async () => {
    window.localStorage.setItem("p2p_access_token", "expired-token");
    window.localStorage.setItem("p2p_refresh_token", "bad-refresh");

    const postSpy = vi.spyOn(axios, "post").mockRejectedValueOnce(new Error("refresh failed"));

    const adapter = vi.fn(async (config) => {
      throw {
        isAxiosError: true,
        config,
        response: { status: 401 },
      };
    });

    await expect(AXIOS_INSTANCE.get("/v1/wallet/balances", { adapter })).rejects.toBeTruthy();
    expect(window.localStorage.getItem("p2p_access_token")).toBeNull();
    expect(window.localStorage.getItem("p2p_refresh_token")).toBeNull();

    postSpy.mockClear();
    await expect(
      AXIOS_INSTANCE.post("/v1/auth/login", { username: "a", password: "b" }, { adapter }),
    ).rejects.toBeTruthy();
    expect(postSpy).not.toHaveBeenCalled();
  });
});
