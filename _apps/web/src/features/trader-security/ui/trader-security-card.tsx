"use client";

import {
  useCreateTraderWithdrawalV1TraderWithdrawalsPost,
  useLinkTraderTelegramV1TraderTelegramPost,
  useSetupTrader2faV1TraderSecurity2faSetupPost,
} from "@generated/endpoints/trader/trader";
import {
  Alert,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Label,
} from "@p2p/ui";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { QrCodeSvg } from "@/shared/ui/qr-code-svg";

export function TraderSecurityCard() {
  const { t } = useTranslation();
  const [telegramChatId, setTelegramChatId] = React.useState("");
  const [targetAddress, setTargetAddress] = React.useState("");
  const [amountUsdt, setAmountUsdt] = React.useState("50.000000");
  const [totpCode, setTotpCode] = React.useState("");

  const linkTelegramMutation = useLinkTraderTelegramV1TraderTelegramPost();
  const setup2faMutation = useSetupTrader2faV1TraderSecurity2faSetupPost();
  const withdrawMutation = useCreateTraderWithdrawalV1TraderWithdrawalsPost();

  const handleLinkTelegram = (e: React.FormEvent) => {
    e.preventDefault();
    linkTelegramMutation.mutate({
      data: { telegram_chat_id: telegramChatId.trim() || null },
    });
  };

  const handleWithdraw = (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetAddress.trim() || !totpCode.trim()) return;
    withdrawMutation.mutate({
      data: {
        target_address: targetAddress.trim(),
        amount_usdt: amountUsdt.trim(),
        totp_code: totpCode.trim(),
      },
    });
  };

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>{t("trader.securityTitle")}</CardTitle>
          <CardDescription>{t("trader.securitySubtitle")}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-6">
          <form onSubmit={handleLinkTelegram} className="space-y-3">
            <div className="space-y-1">
              <Label htmlFor="trader-tg-chat-id">{t("trader.telegramChatId")}</Label>
              <div className="flex gap-2">
                <Input
                  id="trader-tg-chat-id"
                  value={telegramChatId}
                  onChange={(e) => setTelegramChatId(e.target.value)}
                  placeholder="123456789"
                />
                <Button type="submit" variant="glass" disabled={linkTelegramMutation.isPending}>
                  {linkTelegramMutation.isPending
                    ? t("common.loading")
                    : t("trader.linkTelegramBtn")}
                </Button>
              </div>
            </div>
            {linkTelegramMutation.isSuccess && (
              <Alert variant="success">{t("common.success")}</Alert>
            )}
            {linkTelegramMutation.isError && (
              <Alert variant="destructive">{t("common.error")}</Alert>
            )}
          </form>

          <div className="space-y-3 border-t border-white/10 pt-4">
            <div className="flex items-center justify-between">
              <Label>{t("wallet.twoFaTitle")}</Label>
              <Button
                type="button"
                size="sm"
                variant="glass"
                onClick={() => setup2faMutation.mutate()}
                disabled={setup2faMutation.isPending}
              >
                {setup2faMutation.isPending ? t("common.loading") : t("wallet.twoFaSetupBtn")}
              </Button>
            </div>

            {setup2faMutation.data && (
              <div className="flex flex-wrap items-center gap-4 rounded-xl border border-white/10 bg-white/5 p-3">
                <div className="rounded-lg bg-white p-1.5">
                  <QrCodeSvg value={setup2faMutation.data.provisioning_uri} size={128} />
                </div>
                <div className="min-w-0 flex-1 space-y-1">
                  <span className="text-xs text-slate-400">{t("wallet.twoFaSecret")}</span>
                  <p className="break-all font-mono text-xs text-sky-300">
                    {setup2faMutation.data.secret}
                  </p>
                </div>
              </div>
            )}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("wallet.withdrawTitle")}</CardTitle>
          <CardDescription>{t("trader.withdrawSubtitle")}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleWithdraw} className="space-y-4">
            <div className="space-y-1">
              <Label htmlFor="trader-wd-address">{t("wallet.toAddress")}</Label>
              <Input
                id="trader-wd-address"
                value={targetAddress}
                onChange={(e) => setTargetAddress(e.target.value)}
                placeholder="T..."
                required
              />
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="trader-wd-amount">{t("common.amountUsdt")}</Label>
                <Input
                  id="trader-wd-amount"
                  value={amountUsdt}
                  onChange={(e) => setAmountUsdt(e.target.value)}
                  required
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="trader-wd-totp">{t("wallet.totp")}</Label>
                <Input
                  id="trader-wd-totp"
                  inputMode="numeric"
                  maxLength={6}
                  minLength={6}
                  value={totpCode}
                  onChange={(e) => setTotpCode(e.target.value)}
                  required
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
    </div>
  );
}
