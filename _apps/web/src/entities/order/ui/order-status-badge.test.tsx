import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { OrderStatusBadge } from "./order-status-badge";

describe("OrderStatusBadge", () => {
  it("renders i18n key and data-variant for order status", () => {
    render(<OrderStatusBadge status="paid" />);
    const badge = screen.getByText("orderStatus.paid");
    expect(badge).toBeInTheDocument();
    expect(badge).toHaveAttribute("data-variant", "success");
  });
});
