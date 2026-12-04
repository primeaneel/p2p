"use client";

import { useLivenessHealthLiveGet } from "@generated/endpoints/health/health";
import { Badge, Button, Toaster } from "@p2p/ui";
import { LogOut } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";
import { UsdtRubRate } from "@/features/usdt-rub-rate";
import type { Locale } from "@/shared/config/i18n/settings";

/** Minimal Liquid Glass shell with role links, locale switch, and API health pill. */
export function AppShell({ locale, children }: { locale: Locale; children: React.ReactNode }) {
  const { t } = useTranslation();
  const pathname = usePathname() ?? `/${locale}`;
  const { accessToken, traderKey, logout } = useAuth();
  const isSignedIn = Boolean(accessToken || traderKey);

  const healthQuery = useLivenessHealthLiveGet({
    query: { refetchInterval: 30_000, retry: false },
  });

  const nextLocale: Locale = locale === "ru" ? "en" : "ru";
  const switchedPath = pathname.replace(new RegExp(`^/${locale}(?=/|$)`), `/${nextLocale}`);

  const navItems = [
    { href: `/${locale}/user`, label: t("nav.user") },
    { href: `/${locale}/trader`, label: t("nav.trader") },
    { href: `/${locale}/wallet`, label: t("nav.wallet") },
  ];

  return (
    <div className="min-h-screen bg-background">
      <header className="mx-auto max-w-3xl px-4 pt-4">
        <div className="glass-surface flex flex-wrap items-center justify-between gap-3 rounded-surface px-4 py-2.5">
          <div className="flex items-center gap-3">
            <Link href={`/${locale}`} className="text-sm font-bold tracking-tight">
              P2P
            </Link>
            <nav className="flex items-center gap-1">
              {navItems.map((item) => {
                const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
                return (
                  <Button key={item.href} asChild size="xs" variant={active ? "tinted" : "ghost"}>
                    <Link href={item.href}>{item.label}</Link>
                  </Button>
                );
              })}
            </nav>
          </div>

          <div className="flex items-center gap-2">
            {isSignedIn ? <UsdtRubRate variant="badge" /> : null}

            <Badge variant={healthQuery.isSuccess ? "success" : "outline"}>
              {healthQuery.isSuccess ? t("home.live") : t("home.offline")}
            </Badge>

            <Button asChild size="xs" variant="outline">
              <Link href={switchedPath}>{nextLocale.toUpperCase()}</Link>
            </Button>

            {isSignedIn ? (
              <Button type="button" size="xs" variant="ghost" onClick={logout}>
                <LogOut className="size-3.5" />
                {t("nav.logout")}
              </Button>
            ) : (
              <Button asChild size="xs" variant="default">
                <Link href={`/${locale}/auth`}>{t("nav.auth")}</Link>
              </Button>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-4 py-6">{children}</main>
      <Toaster />
    </div>
  );
}
