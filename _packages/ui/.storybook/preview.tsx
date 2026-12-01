import "./storybook.css";
import type { Preview } from "@storybook/react-vite";
import * as React from "react";

const preview: Preview = {
  globalTypes: {
    theme: {
      description: "Color theme",
      toolbar: {
        title: "Theme",
        icon: "mirror",
        items: [
          { value: "dark", title: "Dark (Liquid)" },
          { value: "light", title: "Light (Frosted)" },
        ],
        dynamicTitle: true,
      },
    },
  },
  initialGlobals: {
    theme: "dark",
  },
  parameters: {
    layout: "fullscreen",
    viewport: {
      options: {
        mobile: { name: "Mobile (375px)", styles: { width: "375px", height: "812px" } },
        tablet: { name: "Tablet (768px)", styles: { width: "768px", height: "1024px" } },
        desktop: { name: "Desktop (1280px)", styles: { width: "1280px", height: "800px" } },
      },
    },
  },
  decorators: [
    (Story, context) => {
      const theme = context.globals.theme === "light" ? "light" : "dark";
      if (typeof document !== "undefined") {
        document.documentElement.dataset.theme = theme;
      }
      return (
        <div data-theme={theme} className="liquid-backdrop min-h-screen p-5 text-foreground sm:p-8">
          <Story />
        </div>
      );
    },
  ],
};

export default preview;
