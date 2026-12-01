import type { Meta, StoryObj } from "@storybook/react-vite";

import { AdminTradersCard } from "./admin-traders-card";

const meta: Meta<typeof AdminTradersCard> = {
  title: "Business/Admin/AdminTradersCard",
  component: AdminTradersCard,
};

export default meta;
type Story = StoryObj<typeof AdminTradersCard>;

export const Default: Story = {};
