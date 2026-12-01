import { DisputeVerdict } from "@generated/model";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AdminDisputeSplitScreen } from "./admin-dispute-split-screen";

const postMessageMutate = vi.fn();
const resolveMutate = vi.fn();

vi.mock("@generated/endpoints/admin/admin", () => ({
  useReadDisputeSplitScreenV1AdminDisputesOrderIdGet: () => ({
    isLoading: false,
    refetch: vi.fn(),
    data: {
      order_id: "ord-arb-1",
      order_status: "dispute",
      amount_rub: "5000.00",
      amount_usdt: "50.000000",
      rate_locked: "100.00",
      qr_payload: "https://qr.nspk.ru/AD100004",
      receipts: [
        {
          receipt_id: "rec-1",
          mime_type: "application/pdf",
          pdf_producer: "Tinkoff Bank",
          pdf_creator: null,
          parsed_amount_rub: "5000.00",
          parsed_paid_at: null,
          verification_status: "verified",
          failure_reason: null,
          receipt_url: "https://s3.example.com/rec-1.pdf",
          created_at: "2026-12-01T10:00:00.000Z",
        },
      ],
      messages: [
        {
          message_id: "m-1",
          dispute_id: "d-1",
          sender_type: "user",
          sender_id: "u-1",
          message: "Waiting for confirmation",
          attachment_storage_key: null,
          created_at: "2026-12-01T10:01:00.000Z",
        },
      ],
      audit_logs: [
        {
          audit_id: "a-1",
          actor_type: "user",
          actor_id: "u-1",
          action: "dispute.opened",
          trace_id: null,
          order_id: "ord-arb-1",
          merchant_id: null,
          trader_id: null,
          payload_sanitized: {},
          created_at: "2026-12-01T10:00:30.000Z",
        },
      ],
    },
  }),
  usePostAdminDisputeMessageV1AdminDisputesOrderIdMessagesPost: () => ({
    mutate: postMessageMutate,
    isPending: false,
  }),
  useResolveOrderDisputeV1AdminDisputesOrderIdResolvePost: () => ({
    mutate: resolveMutate,
    isPending: false,
    isSuccess: false,
    isError: false,
  }),
  useAdminRedeliverOrderWebhookV1AdminOrdersOrderIdWebhooksRedeliverPost: () => ({
    mutate: vi.fn(),
    isPending: false,
  }),
}));

describe("AdminDisputeSplitScreen", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders split-screen order, receipt metadata, timeline, and resolves dispute", async () => {
    const user = userEvent.setup();
    render(<AdminDisputeSplitScreen orderId="ord-arb-1" onClose={vi.fn()} />);

    expect(screen.getAllByText("5000.00 RUB")).toHaveLength(2);
    expect(screen.getByText("Producer: Tinkoff Bank")).toBeInTheDocument();
    expect(screen.getByText("dispute.opened")).toBeInTheDocument();
    expect(screen.getByText("Waiting for confirmation")).toBeInTheDocument();

    await user.type(
      screen.getByPlaceholderText("user.disputeMessagePlaceholder"),
      "Verified receipt",
    );
    await user.click(screen.getByRole("button", { name: "user.sendMessage" }));
    expect(postMessageMutate).toHaveBeenCalledWith({
      orderId: "ord-arb-1",
      data: { message: "Verified receipt" },
    });

    await user.click(screen.getByRole("button", { name: "admin.resolveBtn" }));
    expect(resolveMutate).toHaveBeenCalledWith({
      orderId: "ord-arb-1",
      data: {
        verdict: DisputeVerdict.Resolved_Paid,
        actual_rate: null,
        penalty_usdt: "0",
      },
    });
  });
});
