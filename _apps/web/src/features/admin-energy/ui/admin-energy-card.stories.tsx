import type { Meta, StoryObj } from "@storybook/react-vite";

import { AdminEnergyCard } from "./admin-energy-card";

const meta: Meta<typeof AdminEnergyCard> = {
  title: "Business/Admin/AdminEnergyCard",
  component: AdminEnergyCard,
};

export default meta;
type Story = StoryObj<typeof AdminEnergyCard>;

export const Default: Story = {};
