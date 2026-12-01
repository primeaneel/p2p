import type { Meta, StoryObj } from "@storybook/react-vite";

import { OrderDisputeDialog } from "./order-dispute-dialog";

const meta: Meta<typeof OrderDisputeDialog> = {
  title: "Features/OrderDisputeDialog",
  component: OrderDisputeDialog,
};

export default meta;
type Story = StoryObj<typeof OrderDisputeDialog>;

export const OpenDisputeTrigger: Story = {
  args: {
    orderId: "ord-user-101",
    status: "awaiting_receipt",
  },
};

export const ActiveDisputeChatTrigger: Story = {
  args: {
    orderId: "ord-user-102",
    status: "dispute",
  },
};
