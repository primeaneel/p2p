import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { OrderCard } from "./order-card";
import { OrderTtlTimer } from "./order-ttl-timer";

describe("OrderTtlTimer and OrderCard", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("counts down remaining time and shows expired state when TTL reaches zero", () => {
    vi.useFakeTimers();
    const base = new Date("2026-12-01T12:00:00.000Z");
    vi.setSystemTime(base);

    const expiresAt = new Date(base.getTime() + 95_000).toISOString();
    render(<OrderTtlTimer expiresAt={expiresAt} />);

    expect(screen.getByText("01:35")).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(100_000);
    });
    expect(screen.getByText("user.expired")).toBeInTheDocument();
  });

  it("renders order amounts as strings, FSM progress, and PDF receipt download link", () => {
    render(
      <OrderCard
        orderId="ord-001"
        status="paid"
        amountRub="1500.00"
        amountUsdt="15.123456"
        rateLocked="99.18"
        receiptUrl="https://s3.example.com/receipt.pdf"
      />,
    );

    expect(screen.getByText("ord-001")).toBeInTheDocument();
    expect(screen.getByText(/1500\.00 RUB → 15\.123456 USDT/)).toBeInTheDocument();
    expect(screen.getByText(/99\.18/)).toBeInTheDocument();
    expect(screen.getAllByText("orderStatus.paid").length).toBeGreaterThanOrEqual(1);

    const receiptLink = screen.getByRole("link", { name: /user\.downloadReceipt/i });
    expect(receiptLink).toHaveAttribute("href", "https://s3.example.com/receipt.pdf");
  });
});
