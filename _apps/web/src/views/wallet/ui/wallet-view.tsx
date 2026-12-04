"use client";

import {
  getGetWalletBalancesV1WalletBalanceGetQueryKey,
  useGetOrCreateDepositAddressV1WalletDepositAddressPost,
  useGetWalletBalancesV1WalletBalanceGet,
  useSimulateWalletDepositV1WalletDepositSimulatePost,
} from "@generated/endpoints/wallet/wallet";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Skeleton,
  toast,
} from "@p2p/ui";
import { useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { getApiErrorMessage } from "@/shared/lib/error";
import { QrCodeSvg } from "@/shared/ui";

/** Minimal wallet screen for checking USDT balances, TRC-20 deposit address, and dev test top-up. */
export function WalletView() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [simAmount, setSimAmount] = React.useState("100.000000");

  const balanceQuery = useGetWalletBalancesV1WalletBalanceGet();
  const depositAddressMutation = useGetOrCreateDepositAddressV1WalletDepositAddressPost();
  const simulateMutation = useSimulateWalletDepositV1WalletDepositSimulatePost();

  const depositAddress =
    depositAddressMutation.data?.address ?? balanceQuery.data?.deposit_trc20_address ?? null;

  const handleSimulateDeposit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await simulateMutation.mutateAsync({ data: { amount_usdt: simAmount.trim() } });
      await queryClient.invalidateQueries({
        queryKey: getGetWalletBalancesV1WalletBalanceGetQueryKey(),
      });
      toast.success(t("common.success"));
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleGetAddress = async () => {
    try {
      await depositAddressMutation.mutateAsync();
      await queryClient.invalidateQueries({
        queryKey: getGetWalletBalancesV1WalletBalanceGetQueryKey(),
      });
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>{t("wallet.title")}</CardTitle>
          <CardDescription>{t("wallet.subtitle")}</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 sm:grid-cols-2">
          {balanceQuery.isLoading ? (
            <>
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-16 w-full" />
            </>
          ) : (
            <>
              <div className="rounded-control border border-glass-border p-3">
                <p className="text-xs text-muted-foreground">{t("wallet.available")}</p>
                <p className="mt-1 text-xl font-bold tabular-nums">
                  {balanceQuery.data?.available_usdt ?? "0.000000"}
                </p>
              </div>
              <div className="rounded-control border border-glass-border p-3">
                <p className="text-xs text-muted-foreground">{t("wallet.frozen")}</p>
                <p className="mt-1 text-xl font-bold tabular-nums">
                  {balanceQuery.data?.frozen_usdt ?? "0.000000"}
                </p>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-4 sm:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">{t("home.depositAction")} (Dev)</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={(e) => void handleSimulateDeposit(e)} className="space-y-3">
              <div className="space-y-1.5">
                <Label htmlFor="sim-amount">{t("common.amountUsdt")}</Label>
                <Input
                  id="sim-amount"
                  value={simAmount}
                  onChange={(e) => setSimAmount(e.target.value)}
                  required
                />
              </div>
              <Button type="submit" className="w-full" disabled={simulateMutation.isPending}>
                {t("home.depositAction")}
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">{t("wallet.depositAddress")}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {depositAddress ? (
              <div className="flex flex-col items-center gap-2">
                <QrCodeSvg value={depositAddress} size={132} />
                <code className="break-all text-xs text-muted-foreground">{depositAddress}</code>
              </div>
            ) : (
              <Button
                type="button"
                variant="secondary"
                className="w-full"
                onClick={() => void handleGetAddress()}
                disabled={depositAddressMutation.isPending}
              >
                {t("wallet.getAddress")}
              </Button>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
