import { Card, CardContent, CardHeader, CardTitle } from "@p2p/ui";
import type { Meta, StoryObj } from "@storybook/react-vite";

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

export const RussianLocale: Story = {
  args: {
    locale: "ru",
    children: (
      <Card>
        <CardHeader>
          <CardTitle>Контент страницы</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-slate-300">
          На мобильном экране (375px) внизу отображается адаптивная стеклянная панель навигации.
        </CardContent>
      </Card>
    ),
  },
};

export const EnglishLocale: Story = {
  args: {
    locale: "en",
    children: (
      <Card>
        <CardHeader>
          <CardTitle>Page Content</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-slate-300">
          Responsive bottom glass navigation bar is active on mobile viewports.
        </CardContent>
      </Card>
    ),
  },
};
