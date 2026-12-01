import type { Meta, StoryObj } from "@storybook/react-vite";

import { Alert } from "./alert";
import { Badge } from "./badge";

const meta: Meta<typeof Badge> = {
  title: "UI/Badge & Alert",
  component: Badge,
};

export default meta;
type Story = StoryObj<typeof Badge>;

export const BadgesAndAlerts: Story = {
  render: () => (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <Badge>Default</Badge>
        <Badge variant="success">Online</Badge>
        <Badge variant="warning">Dispute</Badge>
        <Badge variant="destructive">Expired</Badge>
        <Badge variant="secondary">Offline</Badge>
        <Badge variant="outline">Verified</Badge>
      </div>

      <div className="space-y-2">
        <Alert>Quote locked at 99.18 RUB/USDT</Alert>
        <Alert variant="success">2FA has been enabled for your account.</Alert>
        <Alert variant="destructive">Invalid or expired refresh token.</Alert>
      </div>
    </div>
  ),
};
