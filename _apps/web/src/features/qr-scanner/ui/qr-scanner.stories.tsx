import type { Meta, StoryObj } from "@storybook/react-vite";

import { QrScanner } from "./qr-scanner";

const meta: Meta<typeof QrScanner> = {
  title: "Features/QrScanner",
  component: QrScanner,
  args: {
    onDetected: () => {},
  },
};

export default meta;
type Story = StoryObj<typeof QrScanner>;

export const Default: Story = {};
