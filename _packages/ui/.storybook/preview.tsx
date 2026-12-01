import "./storybook.css";
import type { Preview } from "@storybook/react-vite";
import * as React from "react";

const preview: Preview = {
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
    (Story) => (
      <div className="liquid-backdrop min-h-screen p-4 text-foreground sm:p-6">
        <Story />
      </div>
    ),
  ],
};

export default preview;
