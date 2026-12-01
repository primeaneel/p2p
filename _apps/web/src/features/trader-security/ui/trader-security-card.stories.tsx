import type { Meta, StoryObj } from "@storybook/react-vite";

import { TraderSecurityCard } from "./trader-security-card";

const meta: Meta<typeof TraderSecurityCard> = {
  title: "Business/Trader/TraderSecurityCard",
  component: TraderSecurityCard,
};

export default meta;
type Story = StoryObj<typeof TraderSecurityCard>;

export const Default: Story = {};
