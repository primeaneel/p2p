import type { Meta, StoryObj } from "@storybook/react-vite";

import { HomeView } from "./home-view";

const meta: Meta<typeof HomeView> = {
  title: "Views/HomeView (Responsive)",
  component: HomeView,
};

export default meta;
type Story = StoryObj<typeof HomeView>;

export const Desktop1280: Story = {
  parameters: { viewport: { defaultViewport: "desktop" } },
};

export const Tablet768: Story = {
  parameters: { viewport: { defaultViewport: "tablet" } },
};

export const Mobile375: Story = {
  parameters: { viewport: { defaultViewport: "mobile" } },
};
