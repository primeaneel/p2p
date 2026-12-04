"use client";

import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@p2p/ui";
import { ArrowRight, QrCode, ShieldCheck, Wallet } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";
import { UsdtRubRate } from "@/features/usdt-rub-rate";
import { DEFAULT_LOCALE, isValidLocale } from "@/shared/config/i18n/settings";

/** Minimal MVP home launcher for User QR payment, Trader workspace, and Wallet. */
export function HomeView() {
  const { t } = useTranslation();
  const { accessToken, traderKey } = useAuth();
  const params = useParams<{ locale?: string }>();
  const locale = params?.locale && isValidLocale(params.locale) ? params.locale : DEFAULT_LOCALE;
  const isSignedIn = Boolean(accessToken || traderKey);

  const shortcuts = [
    {
      href: `/${locale}/user`,
      title: t("home.cards.userTitle"),
      desc: t("home.cards.userDesc"),
      icon: QrCode,
    },
    {
      href: `/${locale}/trader`,
      title: t("home.cards.traderTitle"),
      desc: t("home.cards.traderDesc"),
      icon: ShieldCheck,
    },
    {
      href: `/${locale}/wallet`,
      title: t("home.cards.walletTitle"),
      desc: t("home.cards.walletDesc"),
      icon: Wallet,
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{t("home.title")}</h1>
          <p className="text-sm text-muted-foreground">{t("home.subtitle")}</p>
        </div>
        {!isSignedIn ? (
          <Button asChild size="sm">
            <Link href={`/${locale}/auth`}>{t("auth.loginBtn")}</Link>
          </Button>
        ) : null}
      </div>

      {isSignedIn ? <UsdtRubRate variant="card" /> : null}

      <div className="grid gap-4 sm:grid-cols-3">
        {shortcuts.map(({ href, title, desc, icon: Icon }) => (
          <Card key={href} className="flex flex-col justify-between">
            <CardHeader>
              <Icon className="mb-1 size-5 text-primary" />
              <CardTitle className="text-base">{title}</CardTitle>
              <CardDescription className="text-xs">{desc}</CardDescription>
            </CardHeader>
            <CardContent>
              <Button asChild size="sm" variant="secondary" className="w-full justify-between">
                <Link href={href}>
                  <span>{title}</span>
                  <ArrowRight className="size-4" />
                </Link>
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
