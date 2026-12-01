import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { OrderDisputeDialog } from "./order-dispute-dialog";

const openDisputeMutate = vi.fn();
const sendMessageMutate = vi.fn();

let mockMessages: Array<{
  message_id: string;
  dispute_id: string;
  sender_type: string;
  sender_id: string | null;
  message: string;
  attachment_storage_key: string | null;
  created_at: string;
}> = [];

vi.mock("@generated/endpoints/user/user", () => ({
  useDisputeOrderEndpointV1UserOrdersOrderIdDisputePost: () => ({
    mutate: openDisputeMutate,
    isPending: false,
    isError: false,
  }),
  useGetUserDisputeMessagesV1UserOrdersOrderIdDisputeMessagesGet: () => ({
    data: mockMessages,
    isLoading: false,
    refetch: vi.fn(),
  }),
  usePostUserDisputeMessageV1UserOrdersOrderIdDisputeMessagesPost: () => ({
    mutate: sendMessageMutate,
    isPending: false,
    isError: false,
  }),
}));

describe("OrderDisputeDialog", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockMessages = [];
  });

  it("opens a new dispute with a reason", async () => {
    const user = userEvent.setup();
    render(<OrderDisputeDialog orderId="ord-10" status="awaiting_receipt" />);

    await user.click(screen.getByRole("button", { name: "user.disputeOrder" }));
    await user.type(screen.getByLabelText("user.disputeReason"), "Receipt mismatch");
    await user.click(screen.getByRole("button", { name: "user.disputeOrder" }));

    expect(openDisputeMutate).toHaveBeenCalledWith({
      orderId: "ord-10",
      data: { reason: "Receipt mismatch" },
    });
  });

  it("renders dispute chat messages and sends a new message when order is disputed", async () => {
    const user = userEvent.setup();
    mockMessages = [
      {
        message_id: "msg-1",
        dispute_id: "disp-1",
        sender_type: "admin",
        sender_id: "adm-1",
        message: "Please attach bank statement",
        attachment_storage_key: "disputes/ord-10/statement.pdf",
        created_at: "2026-12-01T11:00:00.000Z",
      },
    ];

    render(<OrderDisputeDialog orderId="ord-10" status="dispute" />);

    await user.click(screen.getByRole("button", { name: "user.disputeChat" }));

    expect(screen.getByText("Please attach bank statement")).toBeInTheDocument();
    expect(screen.getByText("disputes/ord-10/statement.pdf")).toBeInTheDocument();

    await user.type(
      screen.getByPlaceholderText("user.disputeMessagePlaceholder"),
      "Uploaded statement",
    );
    await user.click(screen.getByRole("button", { name: "user.sendMessage" }));

    expect(sendMessageMutate).toHaveBeenCalledWith({
      orderId: "ord-10",
      data: { message: "Uploaded statement" },
    });
  });
});
