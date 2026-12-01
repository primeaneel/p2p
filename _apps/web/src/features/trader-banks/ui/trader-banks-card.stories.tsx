import type { Meta, StoryObj } from "@storybook/react-vite";

import { TraderBanksCard } from "./trader-banks-card";

const meta: Meta<typeof TraderBanksCard> = {
  title: "Business/Trader/TraderBanksCard",
  component: TraderBanksCard,
};

export default meta;
type Story = StoryObj<typeof TraderBanksCard>;

export const Default: Story = {};
