import type { Meta, StoryObj } from "@storybook/react-vite";

import { AdminSettingsCard } from "./admin-settings-card";

const meta: Meta<typeof AdminSettingsCard> = {
  title: "Business/Admin/AdminSettingsCard",
  component: AdminSettingsCard,
};

export default meta;
type Story = StoryObj<typeof AdminSettingsCard>;

export const Default: Story = {};
