import "./storybook.css";
import type { Preview } from "@storybook/react-vite";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createInstance } from "i18next";
import * as React from "react";
import { I18nextProvider, initReactI18next } from "react-i18next";

import { AuthProvider } from "../src/app/providers/auth-provider";
import { ThemeProvider } from "../src/app/providers/theme-provider";
import { AXIOS_INSTANCE } from "../src/shared/api/mutator";
import enCommon from "../src/shared/config/locales/en/common.json";
import ruCommon from "../src/shared/config/locales/ru/common.json";
import { storybookApiAdapter } from "./mocks/api-mock-adapter";

AXIOS_INSTANCE.defaults.adapter = storybookApiAdapter;

const sbI18n = createInstance();
void sbI18n.use(initReactI18next).init({
  lng: "ru",
  fallbackLng: "en",
  resources: {
    ru: { translation: ruCommon },
    en: { translation: enCommon },
  },
  defaultNS: "translation",
  interpolation: { escapeValue: false },
});

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: Infinity },
  },
});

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
        <QueryClientProvider client={queryClient}>
          <I18nextProvider i18n={sbI18n}>
            <ThemeProvider>
              <AuthProvider>
                <div
                  data-theme={theme}
                  className="liquid-backdrop min-h-screen p-5 font-sans text-foreground sm:p-8"
                >
                  <Story />
                </div>
              </AuthProvider>
            </ThemeProvider>
          </I18nextProvider>
        </QueryClientProvider>
      );
    },
  ],
};

export default preview;
