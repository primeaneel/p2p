"use client";

import { createInstance, type i18n as I18nInstance } from "i18next";
import { initReactI18next } from "react-i18next";

import enCommon from "../locales/en/common.json";
import ruCommon from "../locales/ru/common.json";
import { DEFAULT_LOCALE, SUPPORTED_LOCALES, type Locale } from "./settings";

const resources = {
  ru: { common: ruCommon },
  en: { common: enCommon },
} as const;

let instance: I18nInstance | null = null;

export function getI18nInstance(locale: Locale = DEFAULT_LOCALE): I18nInstance {
  if (!instance) {
    instance = createInstance();
    void instance.use(initReactI18next).init({
      resources,
      lng: locale,
      fallbackLng: DEFAULT_LOCALE,
      supportedLngs: [...SUPPORTED_LOCALES],
      defaultNS: "common",
      ns: ["common"],
      interpolation: {
        escapeValue: false,
      },
    });
  } else if (instance.language !== locale) {
    void instance.changeLanguage(locale);
  }
  return instance;
}
