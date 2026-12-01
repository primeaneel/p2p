"use client";

import { Avatar, AvatarFallback, AvatarImage, Button, Skeleton } from "@p2p/ui";
import {
  ArrowLeftRight,
  Bell,
  Clock,
  LayoutDashboard,
  LogOut,
  Search,
  Settings,
  ShieldCheck,
  Store,
  Wallet,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";
import { LanguageSwitcher } from "@/features/language-switcher";
import { LiveNotificationsBar } from "@/features/live-notifications";
import { ThemeSwitcher } from "@/features/theme-switcher";
import type { Locale } from "@/shared/config/i18n/settings";

function FluidDropLogo() {
  return (
    <svg
      width="32"
      height="32"
      viewBox="0 0 36 36"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className="shrink-0 drop-shadow-[0_0_12px_rgba(34,211,238,0.45)]"
    >
      <defs>
        <linearGradient
          id="fluidDropGrad"
          x1="4"
          y1="4"
          x2="32"
          y2="34"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0%" stopColor="#22D3EE" />
          <stop offset="55%" stopColor="#6366F1" />
          <stop offset="100%" stopColor="#D946EF" />
        </linearGradient>
        <radialGradient id="fluidHighlight" cx="35%" cy="30%" r="45%">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.85" />
          <stop offset="100%" stopColor="#FFFFFF" stopOpacity="0" />
        </radialGradient>
      </defs>
      <path
        d="M18 3C18 3 7 14.5 7 22C7 28.075 11.925 33 18 33C24.075 33 29 28.075 29 22C29 14.5 18 3 18 3Z"
        fill="url(#fluidDropGrad)"
      />
      <path
        d="M18 3C18 3 7 14.5 7 22C7 28.075 11.925 33 18 33C24.075 33 29 28.075 29 22C29 14.5 18 3 18 3Z"
        fill="url(#fluidHighlight)"
      />
    </svg>
  );
}

export function AppShell({ locale, children }: { locale: Locale; children: React.ReactNode }) {
  const { t } = useTranslation();
  const pathname = usePathname();
  const { accessToken, traderKey, avatarUrl, displayName, logout } = useAuth();
  const isAuthenticated = Boolean(accessToken || traderKey);
  const initials = displayName ? displayName.slice(0, 2).toUpperCase() : "FP";
  const [headerSearch, setHeaderSearch] = React.useState("");

  const sidebarItems = [
    { href: `/${locale}`, label: "Dashboard", icon: LayoutDashboard, exact: true },
    { href: `/${locale}/user`, label: "P2P Marketplace", icon: Store },
    { href: `/${locale}/user?tab=escrows`, label: "My Escrows", icon: ArrowLeftRight },
    { href: `/${locale}/wallet`, label: "Wallets", icon: Wallet },
    { href: `/${locale}/trader`, label: "Trust Network", icon: ShieldCheck },
    { href: `/${locale}/wallet?tab=history`, label: "History", icon: Clock },
    { href: `/${locale}/admin`, label: "Settings", icon: Settings },
  ];

  const mobileItems = [
    { href: `/${locale}`, label: t("nav.home"), icon: LayoutDashboard },
    { href: `/${locale}/user`, label: t("nav.user"), icon: Store },
    { href: `/${locale}/wallet`, label: t("nav.wallet"), icon: Wallet },
    { href: `/${locale}/trader`, label: t("nav.trader"), icon: ArrowLeftRight },
    { href: `/${locale}/admin`, label: t("nav.admin"), icon: Settings },
  ];

  const activeItem =
    sidebarItems.find((item) =>
      item.exact
        ? pathname === item.href
        : !item.href.includes("?") && pathname.startsWith(item.href),
    ) ?? sidebarItems[0];

  return (
    <div className="liquid-backdrop relative flex min-h-screen overflow-x-hidden text-foreground">
      {/* Ambient Liquid Neon Spheres */}
      <div className="pointer-events-none fixed inset-0 overflow-hidden" aria-hidden="true">
        <div className="absolute -left-24 top-12 size-[420px] rounded-full bg-cyan-500/20 blur-[130px]" />
        <div className="absolute left-1/2 -top-24 size-[380px] -translate-x-1/2 rounded-full bg-indigo-500/20 blur-[140px]" />
        <div className="absolute -right-24 top-1/3 size-[440px] rounded-full bg-fuchsia-500/15 blur-[140px]" />
        <div className="absolute bottom-0 left-1/4 size-[360px] rounded-full bg-violet-500/15 blur-[130px]" />
      </div>

      {/* Left Sidebar (260px) */}
      <aside className="glass-surface relative z-20 hidden w-[260px] shrink-0 flex-col rounded-none border-y-0 border-l-0 border-r border-white/10 p-6 md:flex">
        <Link href={`/${locale}`} className="mb-8 flex items-center gap-3 px-2">
          <FluidDropLogo />
          <span className="text-lg font-bold tracking-tight text-white">FluidP2P</span>
        </Link>

        <nav aria-label="Sidebar navigation" className="flex flex-col gap-1.5">
          {sidebarItems.map((item) => {
            const Icon = item.icon;
            const isActive = item.exact
              ? pathname === item.href
              : !item.href.includes("?") && pathname.startsWith(item.href);
            return (
              <Link
                key={item.label}
                href={item.href}
                className={`relative flex items-center gap-3 rounded-xl px-4 py-3 text-sm transition-all ${
                  isActive
                    ? "border border-white/10 bg-gradient-to-r from-cyan-500/15 via-indigo-500/10 to-transparent font-medium text-white shadow-[inset_0_1px_1px_rgba(255,255,255,0.08)] before:absolute before:left-0 before:top-2 before:bottom-2 before:w-1 before:rounded-r-full before:bg-gradient-to-b before:from-cyan-400 before:to-violet-500"
                    : "text-white/60 hover:bg-white/[0.04] hover:text-white"
                }`}
              >
                <Icon className={`size-4 shrink-0 ${isActive ? "text-cyan-400" : ""}`} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
      </aside>

      {/* Main Workspace */}
      <div className="relative z-10 flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 border-b border-white/5 bg-background/50 backdrop-blur-xl">
          <div className="flex items-center justify-between gap-6 px-6 py-5 md:px-8">
            <h1 className="text-2xl font-bold tracking-tight text-white drop-shadow-[0_0_20px_rgba(34,211,238,0.2)] sm:text-3xl">
              {activeItem.label}
            </h1>

            <div className="hidden max-w-md flex-1 items-center gap-2.5 rounded-xl border border-white/10 bg-white/[0.02] px-4 py-2.5 backdrop-blur-md lg:flex">
              <Search className="size-4 shrink-0 text-white/40" />
              <input
                type="search"
                value={headerSearch}
                onChange={(e) => setHeaderSearch(e.target.value)}
                placeholder={t("common.searchPlaceholder")}
                className="w-full bg-transparent text-sm text-white placeholder:text-white/40 focus:outline-none"
              />
            </div>

            <div className="flex items-center gap-3">
              <LanguageSwitcher currentLocale={locale} />
              <ThemeSwitcher />

              <button
                type="button"
                aria-label="Notifications"
                className="relative inline-flex size-10 items-center justify-center rounded-xl border border-white/10 bg-white/[0.03] text-white/70 transition-colors hover:bg-white/[0.08] hover:text-white"
              >
                <Bell className="size-4" />
                <span className="absolute right-2.5 top-2.5 size-2 rounded-full bg-rose-500 shadow-[0_0_8px_#f43f5e]" />
              </button>

              {isAuthenticated ? (
                <div className="flex items-center gap-2.5 rounded-xl border border-white/10 bg-white/[0.03] py-1.5 pl-2 pr-3">
                  <div className="relative">
                    <Avatar className="size-8 border border-cyan-400/50">
                      {avatarUrl && (
                        <AvatarImage src={avatarUrl} alt={displayName ?? "Telegram user"} />
                      )}
                      <AvatarFallback className="bg-gradient-to-br from-cyan-500/30 to-violet-500/30 text-xs text-white">
                        {initials}
                      </AvatarFallback>
                    </Avatar>
                    <span className="absolute -bottom-0.5 -right-0.5 size-2.5 rounded-full border-2 border-[#060813] bg-emerald-400 shadow-[0_0_8px_#34d399]" />
                  </div>
                  <span className="hidden text-xs font-medium text-emerald-300 sm:inline">
                    Online
                  </span>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="size-7"
                    onClick={logout}
                    title={t("nav.logout")}
                  >
                    <LogOut className="size-3.5" />
                  </Button>
                </div>
              ) : (
                <Button asChild size="sm" variant="default">
                  <Link href={`/${locale}/auth`}>{t("nav.auth")}</Link>
                </Button>
              )}
            </div>
          </div>
        </header>

        <LiveNotificationsBar />

        <main className="mx-auto w-full max-w-7xl flex-1 p-6 pb-28 md:p-8 md:pb-8">
          <React.Suspense
            fallback={
              <div className="space-y-6" aria-busy="true">
                <Skeleton className="h-10 w-64" />
                <Skeleton className="h-48 w-full" />
              </div>
            }
          >
            {children}
          </React.Suspense>
        </main>
      </div>

      {/* Mobile Bottom Glass Bar */}
      <nav
        aria-label="Mobile navigation"
        className="glass-surface fixed inset-x-3 bottom-3 z-40 grid grid-cols-5 gap-1 rounded-2xl p-2 shadow-2xl md:hidden"
      >
        {mobileItems.map((item) => {
          const Icon = item.icon;
          const isActive =
            item.href === `/${locale}` ? pathname === `/${locale}` : pathname.startsWith(item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex flex-col items-center justify-center gap-1 rounded-xl py-2 text-[10px] transition-colors ${
                isActive
                  ? "bg-white/10 font-medium text-white"
                  : "text-white/50 hover:bg-white/[0.04] hover:text-white"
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
