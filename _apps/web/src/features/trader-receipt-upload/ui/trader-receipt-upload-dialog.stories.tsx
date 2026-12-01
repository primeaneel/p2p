import type { Meta, StoryObj } from "@storybook/react-vite";

import { TraderReceiptUploadDialog } from "./trader-receipt-upload-dialog";

const meta: Meta<typeof TraderReceiptUploadDialog> = {
  title: "Features/TraderReceiptUploadDialog",
  component: TraderReceiptUploadDialog,
  args: {
    orderId: "ord-trader-001",
  },
};

export default meta;
type Story = StoryObj<typeof TraderReceiptUploadDialog>;

export const Default: Story = {};
