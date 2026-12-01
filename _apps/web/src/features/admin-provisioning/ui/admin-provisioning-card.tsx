"use client";

import {
  useAdminCreateTraderV1AdminTradersPost,
  useCreditTraderDepositV1AdminTradersTraderIdDepositPost,
  useCreditUserDepositV1AdminUsersUserIdDepositPost,
} from "@generated/endpoints/admin/admin";
import {
  Alert,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@p2p/ui";
import * as React from "react";
import { useTranslation } from "react-i18next";

export function AdminProvisioningCard() {
  const { t } = useTranslation();
  const [traderName, setTraderName] = React.useState("");
  const [spreadRate, setSpreadRate] = React.useState("0.015");
  const [telegramChatId, setTelegramChatId] = React.useState("");

  const [targetType, setTargetType] = React.useState<"trader" | "user">("trader");
  const [targetId, setTargetId] = React.useState("");
  const [depositUsdt, setDepositUsdt] = React.useState("100.000000");

  const createTraderMutation = useAdminCreateTraderV1AdminTradersPost({
    mutation: {
      onSuccess: () => {
        setTraderName("");
        setTelegramChatId("");
      },
    },
  });

  const creditTraderMutation = useCreditTraderDepositV1AdminTradersTraderIdDepositPost();
  const creditUserMutation = useCreditUserDepositV1AdminUsersUserIdDepositPost();

  const handleCreateTrader = (e: React.FormEvent) => {
    e.preventDefault();
    if (!traderName.trim()) return;
    createTraderMutation.mutate({
      data: {
        name: traderName.trim(),
        spread_rate: spreadRate.trim() || "0.015",
        telegram_chat_id: telegramChatId.trim() || null,
      },
    });
  };

  const handleCreditDeposit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetId.trim() || !depositUsdt.trim()) return;
    const idempotencyKey =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `${Date.now()}`;

    if (targetType === "trader") {
      creditTraderMutation.mutate({
        traderId: targetId.trim(),
        data: {
          amount_usdt: depositUsdt.trim(),
          idempotency_key: idempotencyKey,
        },
      });
    } else {
      creditUserMutation.mutate({
        userId: targetId.trim(),
        data: {
          amount_usdt: depositUsdt.trim(),
          idempotency_key: idempotencyKey,
        },
      });
    }
  };

  const creditPending = creditTraderMutation.isPending || creditUserMutation.isPending;
  const creditSuccess = creditTraderMutation.isSuccess || creditUserMutation.isSuccess;
  const creditError = creditTraderMutation.isError || creditUserMutation.isError;

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>{t("admin.createTraderTitle")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <form onSubmit={handleCreateTrader} className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="new-trader-name">{t("admin.traderName")}</Label>
                <Input
                  id="new-trader-name"
                  value={traderName}
                  onChange={(e) => setTraderName(e.target.value)}
                  minLength={2}
                  required
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="new-trader-spread">{t("admin.spreadRate")}</Label>
                <Input
                  id="new-trader-spread"
                  value={spreadRate}
                  onChange={(e) => setSpreadRate(e.target.value)}
                />
              </div>
            </div>

            <div className="space-y-1">
              <Label htmlFor="new-trader-tg">{t("trader.telegramChatId")}</Label>
              <Input
                id="new-trader-tg"
                value={telegramChatId}
                onChange={(e) => setTelegramChatId(e.target.value)}
                placeholder="Optional"
              />
            </div>

            <Button type="submit" disabled={createTraderMutation.isPending}>
              {createTraderMutation.isPending ? t("common.loading") : t("admin.createTraderBtn")}
            </Button>
          </form>

          {createTraderMutation.data && (
            <Alert variant="success" className="break-all font-mono text-xs">
              API Key: {createTraderMutation.data.api_key}
            </Alert>
          )}
          {createTraderMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("admin.creditDepositTitle")}</CardTitle>
        </CardHeader>
        <CardContent>
          <Tabs
            value={targetType}
            onValueChange={(val) => setTargetType(val as "trader" | "user")}
            className="w-full"
          >
            <TabsList className="grid w-full grid-cols-2">
              <TabsTrigger value="trader">{t("nav.trader")}</TabsTrigger>
              <TabsTrigger value="user">{t("admin.userTab")}</TabsTrigger>
            </TabsList>

            <TabsContent value={targetType} className="pt-3">
              <form onSubmit={handleCreditDeposit} className="space-y-3">
                <div className="space-y-1">
                  <Label htmlFor="credit-target-id">
                    {targetType === "trader" ? "Trader ID" : "User ID"}
                  </Label>
                  <Input
                    id="credit-target-id"
                    value={targetId}
                    onChange={(e) => setTargetId(e.target.value)}
                    placeholder="UUID"
                    required
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="credit-amount-usdt">{t("common.amountUsdt")}</Label>
                  <Input
                    id="credit-amount-usdt"
                    value={depositUsdt}
                    onChange={(e) => setDepositUsdt(e.target.value)}
                    required
                  />
                </div>
                <Button type="submit" variant="glass" disabled={creditPending}>
                  {creditPending ? t("common.loading") : t("admin.creditDepositBtn")}
                </Button>
                {creditSuccess && <Alert variant="success">{t("common.success")}</Alert>}
                {creditError && <Alert variant="destructive">{t("common.error")}</Alert>}
              </form>
            </TabsContent>
          </Tabs>
        </CardContent>
      </Card>
    </div>
  );
}
