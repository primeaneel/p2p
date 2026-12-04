"use client";

import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@p2p/ui";
import Link from "next/link";
import { useParams } from "next/navigation";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";
import { DEFAULT_LOCALE, isValidLocale } from "@/shared/config/i18n/settings";

/** Minimal route guard prompting unauthenticated visitors to sign in. */
export function AuthGuard({ children }: { children: React.ReactNode }) {
  const { accessToken, traderKey } = useAuth();
  const { t } = useTranslation();
  const params = useParams<{ locale?: string }>();
  const locale = params?.locale && isValidLocale(params.locale) ? params.locale : DEFAULT_LOCALE;

  if (!accessToken && !traderKey) {
    return (
      <Card className="mx-auto max-w-md">
        <CardHeader>
          <CardTitle>{t("auth.title")}</CardTitle>
          <CardDescription>{t("auth.subtitle")}</CardDescription>
        </CardHeader>
        <CardContent>
          <Button asChild className="w-full">
            <Link href={`/${locale}/auth`}>{t("auth.loginBtn")}</Link>
          </Button>
        </CardContent>
      </Card>
    );
  }

  return <>{children}</>;
}
