import type { AxiosError } from "axios";

interface ApiErrorShape {
  error?: {
    code?: string;
    message?: string;
  };
  detail?: string | Array<{ msg?: string }>;
}

/** Extract a human-readable error message from Axios/FastAPI error payloads. */
export function getApiErrorMessage(err: unknown, fallback = "Request failed"): string {
  const axiosErr = err as AxiosError<ApiErrorShape> | undefined;
  const data = axiosErr?.response?.data;
  if (data?.error?.message) {
    return data.error.code ? `${data.error.code}: ${data.error.message}` : data.error.message;
  }
  if (typeof data?.detail === "string" && data.detail) {
    return data.detail;
  }
  if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
    return data.detail[0].msg;
  }
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return fallback;
}
