import type { Meta, StoryObj } from "@storybook/react-vite";

import { TelegramAuthCard } from "./telegram-auth-card";

const meta: Meta<typeof TelegramAuthCard> = {
  title: "Features/TelegramAuthCard",
  component: TelegramAuthCard,
};

export default meta;
type Story = StoryObj<typeof TelegramAuthCard>;

export const Default: Story = {};
