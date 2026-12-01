"use client";

import { useLivenessHealthLiveGet } from "@generated/endpoints/health/health";
import {
  useEstimateOrderV1UserOrdersQuotePost,
  useListOrdersEndpointV1UserOrdersGet,
} from "@generated/endpoints/user/user";
import { useGetWalletBalancesV1WalletBalancesGet } from "@generated/endpoints/wallet/wallet";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@p2p/ui";
import { ArrowDownUp, ArrowLeftRight, ArrowRight, ShieldCheck, User, Wallet } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";
import { OrderFsmProgress } from "@/entities/order";
import type { Locale } from "@/shared/config/i18n/settings";

export function HomeView() {
  const { t } = useTranslation();
  const params = useParams<{ locale: Locale }>();
  const locale = params.locale ?? "ru";
  const { accessToken } = useAuth();

  const [amountRub, setAmountRub] = React.useState("1500.00");

  const health = useLivenessHealthLiveGet();
  const balancesQuery = useGetWalletBalancesV1WalletBalancesGet({
    query: { enabled: Boolean(accessToken) },
  });
  const ordersQuery = useListOrdersEndpointV1UserOrdersGet(undefined, {
    query: { enabled: Boolean(accessToken) },
  });
  const quoteMutation = useEstimateOrderV1UserOrdersQuotePost();

  const handleQuote = (e: React.FormEvent) => {
    e.preventDefault();
    if (!amountRub.trim()) return;
    quoteMutation.mutate({ data: { amount_rub: amountRub.trim() } });
  };

  const modules = [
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
      <div className="grid gap-8 lg:grid-cols-12">
        {/* Left Column: Balance + Quick Exchange */}
        <div className="space-y-8 lg:col-span-5">
          <Card>
            <CardHeader className="flex flex-row items-start justify-between gap-4">
              <div>
                <CardDescription className="text-white/40">{t("wallet.available")}</CardDescription>
                <CardTitle className="mt-2 text-3xl font-bold tracking-tight text-white">
                  {balancesQuery.isLoading ? (
                    <Skeleton className="h-9 w-44" />
                  ) : (
                    `${balancesQuery.data?.available_usdt ?? "0.000000"} USDT`
                  )}
                </CardTitle>
              </div>
              <Badge variant={health.isSuccess ? "success" : "warning"}>
                {health.isSuccess ? t("home.live") : t("home.offline")}
              </Badge>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <Button asChild variant="default" className="w-full">
                  <Link href={`/${locale}/wallet`}>{t("home.depositAction")}</Link>
                </Button>
                <Button asChild variant="glass" className="w-full">
                  <Link href={`/${locale}/wallet`}>{t("home.withdrawAction")}</Link>
                </Button>
              </div>
              <Button asChild variant="secondary" className="w-full">
                <Link href={`/${locale}/user`}>{t("user.createBtn")}</Link>
              </Button>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>{t("home.quickQuoteTitle")}</CardTitle>
              <CardDescription className="text-white/40">
                {t("home.quickQuoteSubtitle")}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleQuote} className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="home-quote-rub" className="text-white/60">
                    {t("common.amountRub")}
                  </Label>
                  <Input
                    id="home-quote-rub"
                    value={amountRub}
                    onChange={(e) => setAmountRub(e.target.value)}
                    required
                  />
                </div>
                <div className="flex items-center justify-center py-1 text-white/40">
                  <ArrowDownUp className="size-4" />
                </div>
                <div className="rounded-xl border border-white/5 bg-black/40 px-4 py-3 text-sm">
                  <span className="text-xs text-white/40">{t("common.amountUsdt")}: </span>
                  <span className="font-mono font-semibold text-cyan-300">
                    {quoteMutation.data?.total_user_usdt ?? "—"} USDT
                  </span>
                  {quoteMutation.data?.rate_locked && (
                    <span className="ml-2 text-xs text-white/40">
                      ({t("common.rate")}: {quoteMutation.data.rate_locked})
                    </span>
                  )}
                </div>
                <Button
                  type="submit"
                  variant="default"
                  className="w-full"
                  disabled={quoteMutation.isPending}
                >
                  {quoteMutation.isPending ? t("common.loading") : t("user.quoteBtn")}
                </Button>
              </form>
            </CardContent>
          </Card>
        </div>

        {/* Right Column: Active Processing + Workspace Modules */}
        <div className="space-y-8 lg:col-span-7">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between gap-4">
              <div>
                <CardTitle>{t("home.activeProcessingTitle")}</CardTitle>
                <CardDescription className="text-white/40">
                  {t("home.activeProcessingSubtitle")}
                </CardDescription>
              </div>
              <Button asChild size="sm" variant="glass">
                <Link href={`/${locale}/user`}>{t("nav.user")}</Link>
              </Button>
            </CardHeader>
            <CardContent>
              {ordersQuery.isLoading ? (
                <div className="space-y-3">
                  <Skeleton className="h-12 w-full" />
                  <Skeleton className="h-12 w-full" />
                </div>
              ) : ordersQuery.data && ordersQuery.data.length > 0 ? (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>{t("common.orderId")}</TableHead>
                      <TableHead>{t("common.amountRub")}</TableHead>
                      <TableHead>{t("common.amountUsdt")}</TableHead>
                      <TableHead>{t("common.status")}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {ordersQuery.data.slice(0, 5).map((order) => (
                      <TableRow key={order.order_id}>
                        <TableCell className="font-mono text-xs text-white/70">
                          {order.order_id.slice(0, 12)}
                        </TableCell>
                        <TableCell>{order.amount_rub} RUB</TableCell>
                        <TableCell>{order.total_user_usdt} USDT</TableCell>
                        <TableCell className="min-w-36 space-y-1.5">
                          <Badge>{order.status}</Badge>
                          <OrderFsmProgress status={order.status} />
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              ) : (
                <p className="text-sm text-white/40">{t("common.noData")}</p>
              )}
            </CardContent>
          </Card>

          <div className="grid gap-6 sm:grid-cols-2">
            {modules.map((mod) => {
              const Icon = mod.icon;
              return (
                <Link key={mod.href} href={mod.href} className="group block">
                  <Card className="h-full transition-all duration-200 group-hover:-translate-y-0.5 group-hover:border-cyan-400/30">
                    <CardHeader className="flex flex-row items-center justify-between">
                      <div className="flex items-center gap-3">
                        <span className="inline-flex size-10 items-center justify-center rounded-xl border border-white/10 bg-white/[0.04] text-cyan-300">
                          <Icon className="size-4" />
                        </span>
                        <CardTitle className="text-base">{mod.title}</CardTitle>
                      </div>
                      <ArrowRight className="size-4 text-white/40 transition-transform group-hover:translate-x-1 group-hover:text-cyan-300" />
                    </CardHeader>
                    <CardContent>
                      <CardDescription className="text-white/40">{mod.desc}</CardDescription>
                    </CardContent>
                  </Card>
                </Link>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
