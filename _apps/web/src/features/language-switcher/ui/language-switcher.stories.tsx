import type { Meta, StoryObj } from "@storybook/react-vite";

import { LanguageSwitcher } from "./language-switcher";

const meta: Meta<typeof LanguageSwitcher> = {
  title: "Features/LanguageSwitcher",
  component: LanguageSwitcher,
};

export default meta;
type Story = StoryObj<typeof LanguageSwitcher>;

export const RussianActive: Story = {
  args: { currentLocale: "ru" },
};

export const EnglishActive: Story = {
  args: { currentLocale: "en" },
};
