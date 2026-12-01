import type { Meta, StoryObj } from "@storybook/react-vite";

import { QrCodeSvg } from "./qr-code-svg";

const meta: Meta<typeof QrCodeSvg> = {
  title: "Shared/QrCodeSvg",
  component: QrCodeSvg,
};

export default meta;
type Story = StoryObj<typeof QrCodeSvg>;

export const TotpProvisioningUri: Story = {
  args: {
    value: "otpauth://totp/P2P:alice?secret=JBSWY3DPEHPK3PXP&issuer=P2P",
    size: 180,
  },
};

export const SbpQrPayload: Story = {
  args: {
    value: "https://qr.nspk.ru/AD1000041234567890?type=02&bank=100000000111&sum=150000",
    size: 180,
  },
};
