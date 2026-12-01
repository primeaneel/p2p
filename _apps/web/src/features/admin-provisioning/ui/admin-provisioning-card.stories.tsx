import type { Meta, StoryObj } from "@storybook/react-vite";

import { AdminProvisioningCard } from "./admin-provisioning-card";

const meta: Meta<typeof AdminProvisioningCard> = {
  title: "Business/Admin/AdminProvisioningCard",
  component: AdminProvisioningCard,
};

export default meta;
type Story = StoryObj<typeof AdminProvisioningCard>;

export const Default: Story = {};
