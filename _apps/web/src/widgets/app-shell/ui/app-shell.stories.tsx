import { Card, CardContent, CardHeader, CardTitle } from "@p2p/ui";
import type { Meta, StoryObj } from "@storybook/react-vite";
import * as React from "react";

import { useAuth } from "@/app/providers";

import { AppShell } from "./app-shell";

const meta: Meta<typeof AppShell> = {
  title: "Widgets/AppShell",
  component: AppShell,
  parameters: {
    layout: "fullscreen",
  },
};

export default meta;
type Story = StoryObj<typeof AppShell>;

function DemoContent() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>FluidP2P Workspace</CardTitle>
      </CardHeader>
      <CardContent className="text-sm text-white/60">
        Adaptive layout across Desktop (1280px), Tablet (768px), and Mobile (375px).
      </CardContent>
    </Card>
  );
}

function AuthenticatedTelegramDemo() {
  const { setTokens, setUserProfile } = useAuth();
  React.useEffect(() => {
    setTokens("demo-jwt-token", "demo-refresh");
    setUserProfile({
      displayName: "cryptonice",
      avatarUrl: "https://api.dicebear.com/9.x/avataaars/svg?seed=cryptonice",
    });
  }, [setTokens, setUserProfile]);
  return <DemoContent />;
}

export const Desktop1280: Story = {
  parameters: { viewport: { defaultViewport: "desktop" } },
  args: { locale: "ru", children: <DemoContent /> },
};

export const Tablet768: Story = {
  parameters: { viewport: { defaultViewport: "tablet" } },
  args: { locale: "ru", children: <DemoContent /> },
};

export const Mobile375: Story = {
  parameters: { viewport: { defaultViewport: "mobile" } },
  args: { locale: "ru", children: <DemoContent /> },
};

export const WithTelegramAvatar: Story = {
  parameters: { viewport: { defaultViewport: "desktop" } },
  args: { locale: "en", children: <AuthenticatedTelegramDemo /> },
};
