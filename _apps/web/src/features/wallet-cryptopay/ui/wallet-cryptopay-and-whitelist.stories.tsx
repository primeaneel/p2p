import type { Meta, StoryObj } from "@storybook/react-vite";

import { WalletCryptoPayAndWhitelist } from "./wallet-cryptopay-and-whitelist";

const meta: Meta<typeof WalletCryptoPayAndWhitelist> = {
  title: "Business/Wallet/CryptoPayAndWhitelist",
  component: WalletCryptoPayAndWhitelist,
};

export default meta;
type Story = StoryObj<typeof WalletCryptoPayAndWhitelist>;

export const Default: Story = {};
