"use client";

import { useLivenessHealthLiveGet } from "@generated/endpoints/health/health";
import {
  Badge,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  GlassPanel,
} from "@p2p/ui";
import { ArrowLeftRight, ArrowRight, ShieldCheck, User, Wallet } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useTranslation } from "react-i18next";

import type { Locale } from "@/shared/config/i18n/settings";

export function HomeView() {
  const { t } = useTranslation();
  const params = useParams<{ locale: Locale }>();
  const locale = params.locale ?? "ru";
  const health = useLivenessHealthLiveGet();

  const cards = [
    {
      href: `/${locale}/user`,
      title: t("home.cards.userTitle"),
      desc: t("home.cards.userDesc"),
      icon: User,
    },
    {
      href: `/${locale}/wallet`,
      title: t("home.cards.walletTitle"),
      desc: t("home.cards.walletDesc"),
      icon: Wallet,
    },
    {
      href: `/${locale}/trader`,
      title: t("home.cards.traderTitle"),
      desc: t("home.cards.traderDesc"),
      icon: ArrowLeftRight,
    },
    {
      href: `/${locale}/admin`,
      title: t("home.cards.adminTitle"),
      desc: t("home.cards.adminDesc"),
      icon: ShieldCheck,
    },
  ];

  return (
    <div className="space-y-8">
      <GlassPanel className="w-full">
        <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
          <div className="space-y-2">
            <Badge variant="default">{t("home.badge")}</Badge>
            <h1 className="text-3xl font-bold tracking-tight text-white">{t("home.title")}</h1>
            <p className="max-w-2xl text-sm text-slate-300">{t("home.subtitle")}</p>
          </div>
          <div className="flex items-center gap-2 self-start md:self-center">
            <span className="text-xs text-slate-400">{t("home.apiStatus")}:</span>
            <Badge variant={health.isSuccess ? "success" : "warning"}>
              {health.isSuccess ? t("home.live") : t("home.offline")}
            </Badge>
          </div>
        </div>
      </GlassPanel>

      <div className="grid gap-5 sm:grid-cols-2">
        {cards.map((card) => {
          const Icon = card.icon;
          return (
            <Link key={card.href} href={card.href} className="group block">
              <Card className="h-full transition-transform duration-200 group-hover:-translate-y-0.5 group-hover:border-sky-400/40">
                <CardHeader className="flex flex-row items-center justify-between">
                  <div className="flex items-center gap-3">
                    <span className="inline-flex size-10 items-center justify-center rounded-xl border border-sky-400/25 bg-sky-400/15 text-sky-300">
                      <Icon className="size-5" />
                    </span>
                    <CardTitle>{card.title}</CardTitle>
                  </div>
                  <ArrowRight className="size-4 text-slate-400 transition-transform group-hover:translate-x-1 group-hover:text-sky-300" />
                </CardHeader>
                <CardContent>
                  <CardDescription>{card.desc}</CardDescription>
                </CardContent>
              </Card>
            </Link>
          );
        })}
      </div>
    </div>
  );
}
