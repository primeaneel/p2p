import { Button } from "@p2p/ui";
import type { Meta, StoryObj } from "@storybook/react-vite";

import { OrderCard } from "./order-card";

const meta: Meta<typeof OrderCard> = {
  title: "Entities/OrderCard",
  component: OrderCard,
};

export default meta;
type Story = StoryObj<typeof OrderCard>;

const futureIso = new Date(Date.now() + 9 * 60 * 1000).toISOString();

export const CreatedWithTtl: Story = {
  args: {
    orderId: "ord-7f9a-001",
    status: "created",
    amountRub: "1500.00",
    amountUsdt: "15.150000",
    rateLocked: "100.00",
    expiresAt: futureIso,
    action: (
      <Button size="sm" variant="outline">
        Отменить
      </Button>
    ),
  },
};

export const PaidWithReceipt: Story = {
  args: {
    orderId: "ord-7f9a-002",
    status: "paid",
    amountRub: "4200.00",
    amountUsdt: "42.420000",
    rateLocked: "99.01",
    receiptUrl: "https://example.com/receipt.pdf",
  },
};

export const AllStatuses: Story = {
  render: () => (
    <div className="space-y-3">
      <OrderCard
        orderId="ord-001"
        status="created"
        amountRub="1500.00"
        amountUsdt="15.150000"
        rateLocked="100.00"
        expiresAt={futureIso}
      />
      <OrderCard
        orderId="ord-002"
        status="processing"
        amountRub="2500.00"
        amountUsdt="25.250000"
        rateLocked="100.00"
        expiresAt={futureIso}
      />
      <OrderCard
        orderId="ord-003"
        status="awaiting_receipt"
        amountRub="3500.00"
        amountUsdt="35.350000"
        rateLocked="100.00"
        expiresAt={futureIso}
      />
      <OrderCard
        orderId="ord-004"
        status="paid"
        amountRub="4500.00"
        amountUsdt="45.450000"
        rateLocked="100.00"
        receiptUrl="https://example.com/receipt.pdf"
      />
      <OrderCard
        orderId="ord-005"
        status="dispute"
        amountRub="5500.00"
        amountUsdt="55.550000"
        rateLocked="100.00"
      />
    </div>
  ),
};
