"use client";

import {
  useCreateWalletWithdrawalV1WalletWithdrawPost,
  useGetOrCreateDepositAddressV1WalletDepositAddressPost,
  useGetWalletBalancesV1WalletBalancesGet,
  useGetWalletWithdrawalsV1WalletWithdrawalsGet,
} from "@generated/endpoints/wallet/wallet";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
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
import * as React from "react";
import { useTranslation } from "react-i18next";

import { TotpSetupCard } from "@/features/totp-2fa";
import { WalletCryptoPayAndWhitelist } from "@/features/wallet-cryptopay";
import { paginateItems, PaginationControls } from "@/shared/ui/pagination-controls";

export function WalletView() {
  const { t } = useTranslation();
  const [targetAddress, setTargetAddress] = React.useState("");
  const [amountUsdt, setAmountUsdt] = React.useState("10.000000");
  const [totpCode, setTotpCode] = React.useState("");
  const [withdrawalsPage, setWithdrawalsPage] = React.useState(1);

  const balancesQuery = useGetWalletBalancesV1WalletBalancesGet();
  const withdrawalsQuery = useGetWalletWithdrawalsV1WalletWithdrawalsGet();
  const depositAddressMutation = useGetOrCreateDepositAddressV1WalletDepositAddressPost({
    mutation: {
      onSuccess: () => {
        void balancesQuery.refetch();
      },
    },
  });
  const withdrawMutation = useCreateWalletWithdrawalV1WalletWithdrawPost({
    mutation: {
      onSuccess: () => {
        void balancesQuery.refetch();
        void withdrawalsQuery.refetch();
      },
    },
  });

  const handleWithdraw = (e: React.FormEvent) => {
    e.preventDefault();
    withdrawMutation.mutate({
      data: {
        target_address: targetAddress,
        amount_usdt: amountUsdt,
        totp_code: totpCode || null,
      },
    });
  };

  const withdrawalsList = withdrawalsQuery.data ?? [];
  const {
    pageItems: pagedWithdrawals,
    totalPages: totalWithdrawalPages,
    safePage: safeWithdrawalPage,
  } = paginateItems(withdrawalsList, withdrawalsPage, 5);

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold text-white">{t("wallet.title")}</h1>
        <p className="text-sm text-slate-300">{t("wallet.subtitle")}</p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t("wallet.available")}</CardTitle>
          </CardHeader>
          <CardContent className="text-2xl font-bold text-emerald-300">
            {balancesQuery.isLoading ? (
              <Skeleton className="h-8 w-40" />
            ) : (
              `${balancesQuery.data?.available_usdt ?? "0.000000"} USDT`
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t("wallet.frozen")}</CardTitle>
          </CardHeader>
          <CardContent className="text-2xl font-bold text-amber-300">
            {balancesQuery.isLoading ? (
              <Skeleton className="h-8 w-40" />
            ) : (
              `${balancesQuery.data?.frozen_usdt ?? "0.000000"} USDT`
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>{t("wallet.depositAddress")}</CardTitle>
          <Button
            variant="glass"
            size="sm"
            onClick={() => depositAddressMutation.mutate()}
            disabled={depositAddressMutation.isPending}
          >
            {t("wallet.getAddress")}
          </Button>
        </CardHeader>
        <CardContent>
          {balancesQuery.isLoading ? (
            <Skeleton className="h-5 w-64" />
          ) : (
            <p className="font-mono text-sm text-sky-300">
              {depositAddressMutation.data?.address ??
                balancesQuery.data?.deposit_trc20_address ??
                t("common.noData")}
            </p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("wallet.withdrawTitle")}</CardTitle>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleWithdraw} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="withdraw-address">{t("wallet.toAddress")}</Label>
              <Input
                id="withdraw-address"
                value={targetAddress}
                onChange={(e) => setTargetAddress(e.target.value)}
                required
              />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="withdraw-amount">{t("common.amountUsdt")}</Label>
                <Input
                  id="withdraw-amount"
                  value={amountUsdt}
                  onChange={(e) => setAmountUsdt(e.target.value)}
                  required
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="withdraw-totp">{t("wallet.totp")}</Label>
                <Input
                  id="withdraw-totp"
                  value={totpCode}
                  onChange={(e) => setTotpCode(e.target.value)}
                />
              </div>
            </div>
            <Button type="submit" disabled={withdrawMutation.isPending}>
              {withdrawMutation.isPending ? t("common.loading") : t("wallet.withdrawBtn")}
            </Button>
            {withdrawMutation.isSuccess && <Alert variant="success">{t("common.success")}</Alert>}
            {withdrawMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
          </form>
        </CardContent>
      </Card>

      <TotpSetupCard />

      <WalletCryptoPayAndWhitelist onBalanceChanged={() => void balancesQuery.refetch()} />

      <Card>
        <CardHeader>
          <CardTitle>{t("wallet.withdrawals")}</CardTitle>
        </CardHeader>
        <CardContent>
          {withdrawalsQuery.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : pagedWithdrawals.length > 0 ? (
            <div className="space-y-3">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{t("wallet.toAddress")}</TableHead>
                    <TableHead>{t("common.amountUsdt")}</TableHead>
                    <TableHead>{t("common.status")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {pagedWithdrawals.map((w) => (
                    <TableRow key={w.withdrawal_id}>
                      <TableCell className="font-mono text-xs">{w.target_address}</TableCell>
                      <TableCell>{w.amount_usdt} USDT</TableCell>
                      <TableCell>
                        <Badge>{w.status}</Badge>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <PaginationControls
                page={safeWithdrawalPage}
                totalPages={totalWithdrawalPages}
                totalItems={withdrawalsList.length}
                onPageChange={setWithdrawalsPage}
              />
            </div>
          ) : (
            <p className="text-sm text-slate-400">{t("common.noData")}</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
