import axios, {
  type AxiosError,
  type AxiosRequestConfig,
  create,
  type InternalAxiosRequestConfig,
} from "axios";

export const API_BASE_URL =
  (typeof process !== "undefined" ? process.env.NEXT_PUBLIC_API_URL : undefined) ??
  "http://localhost:8000";

const AUTH_CHANGED_EVENT = "p2p-auth-changed";
const ACCESS_TOKEN_KEY = "p2p_access_token";
const REFRESH_TOKEN_KEY = "p2p_refresh_token";
const TRADER_KEY = "p2p_trader_key";

const AUTH_SKIP_REFRESH_PATHS = [
  "/v1/auth/refresh",
  "/v1/auth/login",
  "/v1/auth/register",
  "/v1/auth/telegram/oauth",
  "/v1/auth/token/trader",
];

interface RetryableRequestConfig extends InternalAxiosRequestConfig {
  hasRetried?: boolean;
}

interface RefreshTokenPayload {
  access_token: string;
  refresh_token: string;
}

export const AXIOS_INSTANCE = create({
  baseURL: API_BASE_URL,
  headers: {
    "Content-Type": "application/json",
  },
});

let refreshPromise: Promise<string> | null = null;

function notifyAuthChanged() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(AUTH_CHANGED_EVENT));
    window.dispatchEvent(new CustomEvent("local-storage"));
  }
}

function clearStoredTokens() {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(ACCESS_TOKEN_KEY);
  window.localStorage.removeItem(REFRESH_TOKEN_KEY);
  notifyAuthChanged();
}

async function performTokenRefresh(): Promise<string> {
  if (typeof window === "undefined") {
    throw new Error("Cannot refresh token outside browser");
  }
  const refreshToken = window.localStorage.getItem(REFRESH_TOKEN_KEY);
  if (!refreshToken) {
    clearStoredTokens();
    throw new Error("Missing refresh token");
  }

  try {
    const response = await axios.post<RefreshTokenPayload>(
      `${API_BASE_URL}/v1/auth/refresh`,
      undefined,
      {
        headers: {
          "Content-Type": "application/json",
          "X-Refresh-Token": refreshToken,
        },
      },
    );
    const { access_token: newAccessToken, refresh_token: newRefreshToken } = response.data;
    window.localStorage.setItem(ACCESS_TOKEN_KEY, newAccessToken);
    if (newRefreshToken) {
      window.localStorage.setItem(REFRESH_TOKEN_KEY, newRefreshToken);
    }
    notifyAuthChanged();
    return newAccessToken;
  } catch (error) {
    clearStoredTokens();
    throw error;
  }
}

AXIOS_INSTANCE.interceptors.request.use((config) => {
  if (typeof window !== "undefined") {
    const accessToken = window.localStorage.getItem(ACCESS_TOKEN_KEY);
    if (accessToken && !config.headers.Authorization) {
      config.headers.Authorization = `Bearer ${accessToken}`;
    }

    const traderKey = window.localStorage.getItem(TRADER_KEY);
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

AXIOS_INSTANCE.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const originalRequest = error.config as RetryableRequestConfig | undefined;
    const status = error.response?.status;
    const requestUrl = originalRequest?.url ?? "";

    const shouldSkipRefresh = AUTH_SKIP_REFRESH_PATHS.some((path) => requestUrl.includes(path));

    if (
      typeof window !== "undefined" &&
      status === 401 &&
      originalRequest &&
      !originalRequest.hasRetried &&
      !shouldSkipRefresh
    ) {
      originalRequest.hasRetried = true;
      try {
        if (!refreshPromise) {
          refreshPromise = performTokenRefresh().finally(() => {
            refreshPromise = null;
          });
        }
        const newAccessToken = await refreshPromise;
        originalRequest.headers.Authorization = `Bearer ${newAccessToken}`;
        return AXIOS_INSTANCE(originalRequest);
      } catch {
        return Promise.reject(error);
      }
    }

    return Promise.reject(error);
  },
);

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
