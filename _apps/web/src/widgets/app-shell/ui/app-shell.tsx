"use client";

import { Badge, Button, Skeleton } from "@p2p/ui";
import { ArrowLeftRight, LayoutDashboard, LogOut, ShieldCheck, User, Wallet } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";
import { LanguageSwitcher } from "@/features/language-switcher";
import { LiveNotificationsBar } from "@/features/live-notifications";
import type { Locale } from "@/shared/config/i18n/settings";

export function AppShell({ locale, children }: { locale: Locale; children: React.ReactNode }) {
  const { t } = useTranslation();
  const pathname = usePathname();
  const { accessToken, traderKey, logout } = useAuth();
  const isAuthenticated = Boolean(accessToken || traderKey);

  const navItems = [
    { href: `/${locale}`, label: t("nav.home"), icon: LayoutDashboard },
    { href: `/${locale}/user`, label: t("nav.user"), icon: User },
    { href: `/${locale}/wallet`, label: t("nav.wallet"), icon: Wallet },
    { href: `/${locale}/trader`, label: t("nav.trader"), icon: ArrowLeftRight },
    { href: `/${locale}/admin`, label: t("nav.admin"), icon: ShieldCheck },
  ];

  return (
    <div className="liquid-backdrop min-h-screen flex flex-col text-foreground">
      <header className="sticky top-0 z-40 border-b border-white/10 bg-black/30 backdrop-blur-xl">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
          <Link
            href={`/${locale}`}
            className="flex items-center gap-2 font-semibold tracking-tight text-white"
          >
            <span className="inline-flex size-8 items-center justify-center rounded-xl border border-sky-400/30 bg-sky-400/20 text-sky-300">
              ₽
            </span>
            <span>{t("brand")}</span>
          </Link>

          <nav className="hidden md:flex items-center gap-1">
            {navItems.map((item) => {
              const Icon = item.icon;
              const isActive =
                item.href === `/${locale}`
                  ? pathname === `/${locale}`
                  : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-sm transition-colors ${
                    isActive
                      ? "bg-white/15 font-medium text-white"
                      : "text-slate-300 hover:bg-white/10 hover:text-white"
                  }`}
                >
                  <Icon className="size-4" />
                  {item.label}
                </Link>
              );
            })}
          </nav>

          <div className="flex items-center gap-2">
            <Badge variant={isAuthenticated ? "success" : "secondary"}>
              {isAuthenticated ? t("common.authenticated") : t("common.guest")}
            </Badge>
            <LanguageSwitcher currentLocale={locale} />
            {isAuthenticated ? (
              <Button variant="ghost" size="sm" onClick={logout} title={t("nav.logout")}>
                <LogOut className="size-4" />
              </Button>
            ) : (
              <Button asChild size="sm" variant="glass">
                <Link href={`/${locale}/auth`}>{t("nav.auth")}</Link>
              </Button>
            )}
          </div>
        </div>
      </header>

      <LiveNotificationsBar />

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 pb-24 md:pb-8">
        <React.Suspense
          fallback={
            <div className="space-y-4" aria-busy="true">
              <Skeleton className="h-8 w-56" />
              <Skeleton className="h-40 w-full" />
            </div>
          }
        >
          {children}
        </React.Suspense>
      </main>

      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-3 bottom-3 z-40 grid grid-cols-5 gap-1 rounded-2xl border border-white/15 bg-black/60 p-1.5 backdrop-blur-xl shadow-lg md:hidden"
      >
        {navItems.map((item) => {
          const Icon = item.icon;
          const isActive =
            item.href === `/${locale}` ? pathname === `/${locale}` : pathname.startsWith(item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex flex-col items-center justify-center gap-0.5 rounded-xl py-1.5 text-[10px] transition-colors ${
                isActive
                  ? "bg-white/15 font-medium text-white"
                  : "text-slate-300 hover:bg-white/10 hover:text-white"
              }`}
            >
              <Icon className="size-4" />
              <span className="truncate max-w-full px-1">{item.label}</span>
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
