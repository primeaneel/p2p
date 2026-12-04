import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { formatRateString, UsdtRubRate } from "./usdt-rub-rate";

const mockCustomInstance = vi.fn();

vi.mock("@/shared/api/mutator", () => ({
  customInstance: (...args: unknown[]) => mockCustomInstance(...args),
}));

function renderWithQuery(ui: React.ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>);
}

describe("formatRateString", () => {
  it("trims trailing zeros down to 2 decimals without float arithmetic", () => {
    expect(formatRateString("90.000000")).toBe("90.00");
    expect(formatRateString("95.500000")).toBe("95.50");
    expect(formatRateString("95.123400")).toBe("95.1234");
    expect(formatRateString("100")).toBe("100");
  });
});

describe("UsdtRubRate", () => {
  beforeEach(() => {
    mockCustomInstance.mockReset();
  });

  it("renders compact badge with live rate", async () => {
    mockCustomInstance.mockResolvedValue({
      pair: "USDT/RUB",
      rate: "92.500000",
      updated_at: "2026-12-04T12:00:00Z",
    });

    renderWithQuery(<UsdtRubRate variant="badge" refetchIntervalMs={false} />);

    await waitFor(() => {
      expect(screen.getByText("rate.pair 92.50")).toBeInTheDocument();
    });
  });

  it("renders unavailable badge on fetch failure", async () => {
    mockCustomInstance.mockRejectedValue(new Error("network error"));

    renderWithQuery(<UsdtRubRate variant="badge" refetchIntervalMs={false} />);

    await waitFor(() => {
      expect(screen.getByText("rate.pair —")).toBeInTheDocument();
    });
  });

  it("renders card variant and supports manual refresh", async () => {
    mockCustomInstance
      .mockResolvedValueOnce({
        pair: "USDT/RUB",
        rate: "91.250000",
        updated_at: "2026-12-04T12:00:00Z",
      })
      .mockResolvedValueOnce({
        pair: "USDT/RUB",
        rate: "91.750000",
        updated_at: "2026-12-04T12:01:00Z",
      });

    renderWithQuery(<UsdtRubRate variant="card" refetchIntervalMs={false} />);

    await waitFor(() => {
      expect(screen.getByText("1 USDT = 91.25 RUB")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "common.refresh" }));

    await waitFor(() => {
      expect(screen.getByText("1 USDT = 91.75 RUB")).toBeInTheDocument();
    });
    expect(mockCustomInstance).toHaveBeenCalledTimes(2);
  });
});
