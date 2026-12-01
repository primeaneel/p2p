import { type AxiosRequestConfig, create } from "axios";

export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export const AXIOS_INSTANCE = create({
  baseURL: API_BASE_URL,
  headers: {
    "Content-Type": "application/json",
  },
});

AXIOS_INSTANCE.interceptors.request.use((config) => {
  if (typeof window !== "undefined") {
    const accessToken = window.localStorage.getItem("p2p_access_token");
    if (accessToken && !config.headers.Authorization) {
      config.headers.Authorization = `Bearer ${accessToken}`;
    }

    const traderKey = window.localStorage.getItem("p2p_trader_key");
    if (traderKey && !config.headers["X-Trader-Key"]) {
      config.headers["X-Trader-Key"] = traderKey;
    }

    const method = config.method?.toUpperCase();
    if (
      (method === "POST" || method === "PUT" || method === "PATCH") &&
      !config.headers["Idempotency-Key"] &&
      typeof crypto !== "undefined" &&
      typeof crypto.randomUUID === "function"
    ) {
      config.headers["Idempotency-Key"] = crypto.randomUUID();
    }
  }
  return config;
});

export const customInstance = <T>(
  config: AxiosRequestConfig,
  options?: AxiosRequestConfig,
): Promise<T> => {
  const controller = new AbortController();
  const promise = AXIOS_INSTANCE({
    ...config,
    ...options,
    signal: options?.signal ?? config.signal ?? controller.signal,
  }).then(({ data }) => data as T);

  return promise;
};

export default customInstance;
