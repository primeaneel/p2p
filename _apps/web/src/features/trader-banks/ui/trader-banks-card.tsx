"use client";

import {
  useGetTraderBanksV1TraderBanksGet,
  useSaveTraderBankV1TraderBanksPost,
  useUpdateTraderWhitelistV1TraderSecurityWhitelistPost,
} from "@generated/endpoints/trader/trader";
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
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@p2p/ui";
import * as React from "react";
import { useTranslation } from "react-i18next";

export function TraderBanksCard() {
  const { t } = useTranslation();
  const [bankName, setBankName] = React.useState("");
  const [accountLabel, setAccountLabel] = React.useState("");
  const [dailyLimitRub, setDailyLimitRub] = React.useState("300000");

  const [whitelistAddress, setWhitelistAddress] = React.useState("");
  const [whitelistTotp, setWhitelistTotp] = React.useState("");

  const banksQuery = useGetTraderBanksV1TraderBanksGet();
  const saveBankMutation = useSaveTraderBankV1TraderBanksPost({
    mutation: {
      onSuccess: () => {
        setBankName("");
        setAccountLabel("");
        void banksQuery.refetch();
      },
    },
  });

  const whitelistMutation = useUpdateTraderWhitelistV1TraderSecurityWhitelistPost();

  const handleSaveBank = (e: React.FormEvent) => {
    e.preventDefault();
    if (!bankName.trim() || !accountLabel.trim()) return;
    saveBankMutation.mutate({
      data: {
        bank_name: bankName.trim(),
        account_label: accountLabel.trim(),
        daily_limit_rub: dailyLimitRub.trim(),
      },
    });
  };

  const handleSaveWhitelist = (e: React.FormEvent) => {
    e.preventDefault();
    if (!whitelistAddress.trim() || !whitelistTotp.trim()) return;
    whitelistMutation.mutate({
      data: {
        address: whitelistAddress.trim(),
        totp_code: whitelistTotp.trim(),
      },
    });
  };

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>{t("trader.banksTitle")}</CardTitle>
          <CardDescription>{t("trader.banksSubtitle")}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <form onSubmit={handleSaveBank} className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="trader-bank-name">{t("trader.bankName")}</Label>
                <Input
                  id="trader-bank-name"
                  value={bankName}
                  onChange={(e) => setBankName(e.target.value)}
                  placeholder="Sberbank / Tinkoff"
                  required
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="trader-account-label">{t("trader.accountLabel")}</Label>
                <Input
                  id="trader-account-label"
                  value={accountLabel}
                  onChange={(e) => setAccountLabel(e.target.value)}
                  placeholder="*4242 Main"
                  required
                />
              </div>
            </div>
            <div className="space-y-1">
              <Label htmlFor="trader-daily-limit">{t("trader.dailyLimitRub")}</Label>
              <Input
                id="trader-daily-limit"
                value={dailyLimitRub}
                onChange={(e) => setDailyLimitRub(e.target.value)}
                required
              />
            </div>
            <Button type="submit" disabled={saveBankMutation.isPending}>
              {saveBankMutation.isPending ? t("common.loading") : t("trader.saveBankBtn")}
            </Button>
            {saveBankMutation.isSuccess && <Alert variant="success">{t("common.success")}</Alert>}
            {saveBankMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
          </form>

          {banksQuery.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : banksQuery.data && banksQuery.data.length > 0 ? (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t("trader.bankName")}</TableHead>
                  <TableHead>{t("trader.accountLabel")}</TableHead>
                  <TableHead>{t("trader.dailyLimitRub")}</TableHead>
                  <TableHead>{t("common.status")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {banksQuery.data.map((bank) => (
                  <TableRow key={bank.bank_account_id}>
                    <TableCell>{bank.bank_name}</TableCell>
                    <TableCell className="font-mono text-xs">{bank.account_label}</TableCell>
                    <TableCell>{bank.daily_limit_rub} RUB</TableCell>
                    <TableCell>
                      <Badge variant={bank.is_active ? "success" : "secondary"}>
                        {bank.is_active ? t("trader.active") : t("trader.inactive")}
                      </Badge>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : (
            <p className="text-sm text-slate-400">{t("common.noData")}</p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("trader.whitelistTitle")}</CardTitle>
          <CardDescription>{t("trader.whitelistSubtitle")}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSaveWhitelist} className="space-y-4">
            <div className="space-y-1">
              <Label htmlFor="trader-whitelist-address">{t("wallet.toAddress")}</Label>
              <Input
                id="trader-whitelist-address"
                value={whitelistAddress}
                onChange={(e) => setWhitelistAddress(e.target.value)}
                placeholder="T..."
                required
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="trader-whitelist-totp">{t("wallet.totp")}</Label>
              <Input
                id="trader-whitelist-totp"
                inputMode="numeric"
                maxLength={6}
                minLength={6}
                value={whitelistTotp}
                onChange={(e) => setWhitelistTotp(e.target.value)}
                required
              />
            </div>
            <Button type="submit" variant="glass" disabled={whitelistMutation.isPending}>
              {whitelistMutation.isPending ? t("common.loading") : t("trader.saveWhitelistBtn")}
            </Button>
            {whitelistMutation.isSuccess && <Alert variant="success">{t("common.success")}</Alert>}
            {whitelistMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
