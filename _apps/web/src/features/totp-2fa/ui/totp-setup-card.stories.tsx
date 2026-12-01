import type { Meta, StoryObj } from "@storybook/react-vite";

import { TotpSetupCard } from "./totp-setup-card";

const meta: Meta<typeof TotpSetupCard> = {
  title: "Features/TotpSetupCard",
  component: TotpSetupCard,
};

export default meta;
type Story = StoryObj<typeof TotpSetupCard>;

export const Default: Story = {};
