import { GlassEffects } from "@p2p/ui";
import { notFound } from "next/navigation";
import * as React from "react";

import { AuthProvider, I18nProvider, QueryProvider, ThemeProvider } from "@/app/providers";
import { isValidLocale, SUPPORTED_LOCALES } from "@/shared/config/i18n/settings";
import { AppShell } from "@/widgets/app-shell";

export function generateStaticParams() {
  return SUPPORTED_LOCALES.map((locale) => ({ locale }));
}

export default async function LocaleLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;

  if (!isValidLocale(locale)) {
    notFound();
  }

  return (
    <ThemeProvider>
      <GlassEffects />
      <I18nProvider locale={locale}>
        <QueryProvider>
          <AuthProvider>
            <AppShell locale={locale}>{children}</AppShell>
          </AuthProvider>
        </QueryProvider>
      </I18nProvider>
    </ThemeProvider>
  );
}
