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

  const activeItem = navItems.find((item) =>
    item.href === `/${locale}` ? pathname === `/${locale}` : pathname.startsWith(item.href),
  );

  return (
    <div className="liquid-backdrop min-h-screen flex text-foreground">
      <aside className="hidden md:flex w-60 shrink-0 flex-col border-r border-white/10 bg-slate-950/45 p-4 backdrop-blur-2xl">
        <nav aria-label="Sidebar navigation" className="mt-2 flex flex-col gap-1.5">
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
                className={`inline-flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm transition-all ${
                  isActive
                    ? "border border-white/15 bg-white/12 font-medium text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.18)]"
                    : "text-slate-300 hover:bg-white/8 hover:text-white"
                }`}
              >
                <Icon className="size-4 shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-40 border-b border-white/10 bg-slate-950/35 backdrop-blur-xl">
          <div className="flex items-center justify-between gap-4 px-4 py-3 md:px-8">
            <span className="text-base font-semibold tracking-tight text-white">
              {activeItem?.label ?? t("nav.home")}
            </span>

            <div className="flex items-center gap-2">
              <Badge
                variant={isAuthenticated ? "success" : "secondary"}
                className="hidden sm:inline-flex"
              >
                {isAuthenticated ? t("common.authenticated") : t("common.guest")}
              </Badge>
              <LanguageSwitcher currentLocale={locale} />
              {isAuthenticated ? (
                <Button variant="ghost" size="sm" onClick={logout} title={t("nav.logout")}>
                  <LogOut className="size-4" />
                </Button>
              ) : (
                <Button asChild size="sm" variant="default">
                  <Link href={`/${locale}/auth`}>{t("nav.auth")}</Link>
                </Button>
              )}
            </div>
          </div>
        </header>

        <LiveNotificationsBar />

        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 pb-24 md:px-8 md:py-8 md:pb-8">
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
      </div>

      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-3 bottom-3 z-40 grid grid-cols-5 gap-1 rounded-2xl border border-white/15 bg-slate-950/75 p-1.5 backdrop-blur-2xl shadow-lg md:hidden"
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
              <span className="max-w-full truncate px-1">{item.label}</span>
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
