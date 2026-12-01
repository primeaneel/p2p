import type { Meta, StoryObj } from "@storybook/react-vite";

import { TraderDisputeDialog } from "./trader-dispute-dialog";

const meta: Meta<typeof TraderDisputeDialog> = {
  title: "Features/TraderDisputeDialog",
  component: TraderDisputeDialog,
};

export default meta;
type Story = StoryObj<typeof TraderDisputeDialog>;

export const OpenTraderDisputeTrigger: Story = {
  args: {
    orderId: "ord-trader-201",
    status: "processing",
  },
};

export const ActiveTraderDisputeChatTrigger: Story = {
  args: {
    orderId: "ord-trader-202",
    status: "dispute",
  },
};
