"use client";

import * as React from "react";
import { I18nextProvider } from "react-i18next";

import { getI18nInstance } from "@/shared/config/i18n/client";
import type { Locale } from "@/shared/config/i18n/settings";

export function I18nProvider({ locale, children }: { locale: Locale; children: React.ReactNode }) {
  const i18n = React.useMemo(() => getI18nInstance(locale), [locale]);

  React.useEffect(() => {
    if (i18n.language !== locale) {
      void i18n.changeLanguage(locale);
    }
  }, [i18n, locale]);

  return <I18nextProvider i18n={i18n}>{children}</I18nextProvider>;
}
