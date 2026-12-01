"use client";

import {
  useAdminGetTronEnergyStatusV1AdminBlockchainEnergyStatusGet,
  useAdminRentTronEnergyV1AdminBlockchainEnergyRentPost,
} from "@generated/endpoints/admin/admin";
import {
  Alert,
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
} from "@p2p/ui";
import * as React from "react";
import { useTranslation } from "react-i18next";

export function AdminEnergyCard() {
  const { t } = useTranslation();
  const [recipientAddress, setRecipientAddress] = React.useState("");
  const [energyAmount, setEnergyAmount] = React.useState("65000");
  const [durationHours, setDurationHours] = React.useState("1");

  const statusQuery = useAdminGetTronEnergyStatusV1AdminBlockchainEnergyStatusGet();
  const rentMutation = useAdminRentTronEnergyV1AdminBlockchainEnergyRentPost({
    mutation: {
      onSuccess: () => {
        void statusQuery.refetch();
      },
    },
  });

  const handleRent = (e: React.FormEvent) => {
    e.preventDefault();
    if (!recipientAddress.trim()) return;
    rentMutation.mutate({
      data: {
        recipient_address: recipientAddress.trim(),
        energy_amount: Number(energyAmount),
        duration_hours: Number(durationHours),
      },
    });
  };

  const data = statusQuery.data;

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <div>
          <CardTitle>{t("admin.energyTitle")}</CardTitle>
          <CardDescription>{t("admin.energySubtitle")}</CardDescription>
        </div>
        <div className="flex items-center gap-2">
          {data && (
            <Badge variant={data.fee_station_enabled ? "success" : "secondary"}>
              {data.provider}
            </Badge>
          )}
          <Button variant="ghost" size="sm" onClick={() => void statusQuery.refetch()}>
            {t("common.refresh")}
          </Button>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        {statusQuery.isLoading ? (
          <Skeleton className="h-16 w-full" />
        ) : (
          data && (
            <div className="grid gap-3 sm:grid-cols-4 rounded-xl border border-white/10 bg-white/5 p-3 text-xs">
              <div>
                <span className="text-slate-400">TRX Balance</span>
                <p className="font-mono text-sm text-white">{data.trx_balance} TRX</p>
              </div>
              <div>
                <span className="text-slate-400">Energy</span>
                <p className="font-mono text-sm text-emerald-300">
                  {data.energy_available} / {data.energy_limit}
                </p>
              </div>
              <div>
                <span className="text-slate-400">Bandwidth</span>
                <p className="font-mono text-sm text-sky-300">
                  {data.bandwidth_available} / {data.bandwidth_limit}
                </p>
              </div>
              <div>
                <span className="text-slate-400">Hot Wallet</span>
                <p className="truncate font-mono text-slate-200">
                  {data.hot_wallet_address ?? "—"}
                </p>
              </div>
            </div>
          )
        )}

        <form
          onSubmit={handleRent}
          className="grid gap-3 sm:grid-cols-[1fr_auto_auto_auto] items-end"
        >
          <div className="space-y-1">
            <Label htmlFor="energy-recipient">{t("wallet.toAddress")}</Label>
            <Input
              id="energy-recipient"
              value={recipientAddress}
              onChange={(e) => setRecipientAddress(e.target.value)}
              placeholder="T..."
              required
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="energy-amount">{t("admin.energyAmount")}</Label>
            <Input
              id="energy-amount"
              type="number"
              min={1000}
              max={1000000}
              value={energyAmount}
              onChange={(e) => setEnergyAmount(e.target.value)}
              className="w-28"
              required
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="energy-hours">{t("admin.energyHours")}</Label>
            <Input
              id="energy-hours"
              type="number"
              min={1}
              max={72}
              value={durationHours}
              onChange={(e) => setDurationHours(e.target.value)}
              className="w-20"
              required
            />
          </div>
          <Button type="submit" variant="glass" disabled={rentMutation.isPending}>
            {rentMutation.isPending ? t("common.loading") : t("admin.rentEnergyBtn")}
          </Button>
        </form>

        {rentMutation.isSuccess && <Alert variant="success">{t("common.success")}</Alert>}
        {rentMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
      </CardContent>
    </Card>
  );
}
