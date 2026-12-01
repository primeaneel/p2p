import type { Meta, StoryObj } from "@storybook/react-vite";

import { AdminWithdrawalsCard } from "./admin-withdrawals-card";

const meta: Meta<typeof AdminWithdrawalsCard> = {
  title: "Business/Admin/AdminWithdrawalsCard",
  component: AdminWithdrawalsCard,
};

export default meta;
type Story = StoryObj<typeof AdminWithdrawalsCard>;

export const Default: Story = {};
