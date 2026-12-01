"use client";

import {
  useCreateCryptoPayInvoiceV1WalletCryptoPayInvoicePost,
  useCreateCryptoPayPayoutV1WalletCryptoPayPayoutPost,
  useGetCryptoPayStatusV1WalletCryptoPayStatusGet,
  useUpdateWalletWhitelistV1WalletWhitelistPost,
} from "@generated/endpoints/wallet/wallet";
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
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@p2p/ui";
import { ExternalLink } from "lucide-react";
import * as React from "react";
import { useTranslation } from "react-i18next";

export function WalletCryptoPayAndWhitelist({
  onBalanceChanged,
}: {
  onBalanceChanged?: () => void;
}) {
  const { t } = useTranslation();
  const [invoiceAmount, setInvoiceAmount] = React.useState("20.00");
  const [invoiceDesc, setInvoiceDesc] = React.useState("");
  const [payoutAmount, setPayoutAmount] = React.useState("10.00");
  const [payoutTotp, setPayoutTotp] = React.useState("");
  const [whitelistAddress, setWhitelistAddress] = React.useState("");
  const [whitelistTotp, setWhitelistTotp] = React.useState("");

  const statusQuery = useGetCryptoPayStatusV1WalletCryptoPayStatusGet();
  const invoiceMutation = useCreateCryptoPayInvoiceV1WalletCryptoPayInvoicePost();
  const payoutMutation = useCreateCryptoPayPayoutV1WalletCryptoPayPayoutPost({
    mutation: {
      onSuccess: () => {
        onBalanceChanged?.();
      },
    },
  });
  const whitelistMutation = useUpdateWalletWhitelistV1WalletWhitelistPost();

  const handleInvoice = (e: React.FormEvent) => {
    e.preventDefault();
    invoiceMutation.mutate({
      data: {
        amount_usdt: invoiceAmount.trim(),
        description: invoiceDesc.trim() || null,
      },
    });
  };

  const handlePayout = (e: React.FormEvent) => {
    e.preventDefault();
    payoutMutation.mutate({
      data: {
        amount_usdt: payoutAmount.trim(),
        totp_code: payoutTotp.trim() || null,
      },
    });
  };

  const handleWhitelist = (e: React.FormEvent) => {
    e.preventDefault();
    if (!whitelistAddress.trim()) return;
    whitelistMutation.mutate({
      data: {
        address: whitelistAddress.trim(),
        totp_code: whitelistTotp.trim() || null,
      },
    });
  };

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <div>
            <CardTitle>{t("wallet.cryptoPayTitle")}</CardTitle>
            <CardDescription>{t("wallet.cryptoPaySubtitle")}</CardDescription>
          </div>
          {statusQuery.data && (
            <Badge variant={statusQuery.data.enabled ? "success" : "secondary"}>
              {statusQuery.data.enabled
                ? `@${statusQuery.data.bot_username}`
                : t("trader.inactive")}
            </Badge>
          )}
        </CardHeader>

        <CardContent>
          <Tabs defaultValue="deposit" className="w-full">
            <TabsList className="grid w-full grid-cols-2">
              <TabsTrigger value="deposit">{t("wallet.cryptoPayDepositTab")}</TabsTrigger>
              <TabsTrigger value="payout">{t("wallet.cryptoPayPayoutTab")}</TabsTrigger>
            </TabsList>

            <TabsContent value="deposit" className="space-y-4 pt-3">
              <form onSubmit={handleInvoice} className="space-y-3">
                <div className="space-y-1">
                  <Label htmlFor="cp-invoice-amount">{t("common.amountUsdt")}</Label>
                  <Input
                    id="cp-invoice-amount"
                    value={invoiceAmount}
                    onChange={(e) => setInvoiceAmount(e.target.value)}
                    required
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="cp-invoice-desc">{t("wallet.cryptoPayDesc")}</Label>
                  <Input
                    id="cp-invoice-desc"
                    value={invoiceDesc}
                    onChange={(e) => setInvoiceDesc(e.target.value)}
                  />
                </div>
                <Button type="submit" disabled={invoiceMutation.isPending}>
                  {invoiceMutation.isPending ? t("common.loading") : t("wallet.createInvoiceBtn")}
                </Button>
              </form>

              {invoiceMutation.data && (
                <Alert variant="success" className="flex items-center justify-between gap-2">
                  <span>
                    #{invoiceMutation.data.invoice_id} ({invoiceMutation.data.amount_usdt} USDT)
                  </span>
                  <Button asChild size="sm" variant="glass">
                    <a
                      href={invoiceMutation.data.bot_invoice_url || invoiceMutation.data.pay_url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <ExternalLink className="mr-1 h-3.5 w-3.5" />
                      {t("wallet.payInTelegram")}
                    </a>
                  </Button>
                </Alert>
              )}
              {invoiceMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
            </TabsContent>

            <TabsContent value="payout" className="space-y-4 pt-3">
              <form onSubmit={handlePayout} className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label htmlFor="cp-payout-amount">{t("common.amountUsdt")}</Label>
                    <Input
                      id="cp-payout-amount"
                      value={payoutAmount}
                      onChange={(e) => setPayoutAmount(e.target.value)}
                      required
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="cp-payout-totp">{t("wallet.totp")}</Label>
                    <Input
                      id="cp-payout-totp"
                      inputMode="numeric"
                      maxLength={6}
                      value={payoutTotp}
                      onChange={(e) => setPayoutTotp(e.target.value)}
                    />
                  </div>
                </div>
                <Button type="submit" variant="glass" disabled={payoutMutation.isPending}>
                  {payoutMutation.isPending ? t("common.loading") : t("wallet.cryptoPayPayoutBtn")}
                </Button>
                {payoutMutation.isSuccess && <Alert variant="success">{t("common.success")}</Alert>}
                {payoutMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
              </form>
            </TabsContent>
          </Tabs>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("trader.whitelistTitle")}</CardTitle>
          <CardDescription>{t("wallet.whitelistSubtitle")}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleWhitelist} className="space-y-4">
            <div className="space-y-1">
              <Label htmlFor="wallet-whitelist-address">{t("wallet.toAddress")}</Label>
              <Input
                id="wallet-whitelist-address"
                value={whitelistAddress}
                onChange={(e) => setWhitelistAddress(e.target.value)}
                placeholder="T..."
                required
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="wallet-whitelist-totp">{t("wallet.totp")}</Label>
              <Input
                id="wallet-whitelist-totp"
                inputMode="numeric"
                maxLength={6}
                value={whitelistTotp}
                onChange={(e) => setWhitelistTotp(e.target.value)}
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
