"use client";

import {
  useGetSettingsEndpointV1AdminSettingsGet,
  usePatchSettingsEndpointV1AdminSettingsPatch,
} from "@generated/endpoints/admin/admin";
import { Alert, Button, Card, CardContent, CardHeader, CardTitle, Input, Label } from "@p2p/ui";
import * as React from "react";
import { useTranslation } from "react-i18next";

export function AdminSettingsCard() {
  const { t } = useTranslation();
  const settingsQuery = useGetSettingsEndpointV1AdminSettingsGet();

  const [spreadPlatform, setSpreadPlatform] = React.useState("");
  const [serviceFeeRate, setServiceFeeRate] = React.useState("");
  const [traderRewardRate, setTraderRewardRate] = React.useState("");
  const [minOrderRub, setMinOrderRub] = React.useState("");
  const [maxOrderRub, setMaxOrderRub] = React.useState("");

  const patchMutation = usePatchSettingsEndpointV1AdminSettingsPatch({
    mutation: {
      onSuccess: () => {
        void settingsQuery.refetch();
      },
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    patchMutation.mutate({
      data: {
        spread_platform: spreadPlatform.trim() || null,
        service_fee_rate: serviceFeeRate.trim() || null,
        trader_reward_rate: traderRewardRate.trim() || null,
        min_order_rub: minOrderRub.trim() || null,
        max_order_rub: maxOrderRub.trim() || null,
      },
    });
  };

  const current = settingsQuery.data;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("admin.settings")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <form onSubmit={handleSubmit} className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="space-y-1">
              <Label htmlFor="set-spread">{t("admin.spreadPlatform")}</Label>
              <Input
                id="set-spread"
                value={spreadPlatform}
                onChange={(e) => setSpreadPlatform(e.target.value)}
                placeholder={current?.spread_platform ?? "0.02"}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="set-fee">{t("admin.serviceFeeRate")}</Label>
              <Input
                id="set-fee"
                value={serviceFeeRate}
                onChange={(e) => setServiceFeeRate(e.target.value)}
                placeholder={current?.service_fee_rate ?? "0.01"}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="set-reward">{t("admin.traderRewardRate")}</Label>
              <Input
                id="set-reward"
                value={traderRewardRate}
                onChange={(e) => setTraderRewardRate(e.target.value)}
                placeholder={current?.trader_reward_rate ?? "0.01"}
              />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="set-min-rub">{t("admin.minOrderRub")}</Label>
              <Input
                id="set-min-rub"
                value={minOrderRub}
                onChange={(e) => setMinOrderRub(e.target.value)}
                placeholder={current?.min_order_rub ?? "100"}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="set-max-rub">{t("admin.maxOrderRub")}</Label>
              <Input
                id="set-max-rub"
                value={maxOrderRub}
                onChange={(e) => setMaxOrderRub(e.target.value)}
                placeholder={current?.max_order_rub ?? "100000"}
              />
            </div>
          </div>

          <Button type="submit" size="sm" disabled={patchMutation.isPending}>
            {patchMutation.isPending ? t("common.loading") : t("admin.saveSettings")}
          </Button>

          {patchMutation.isSuccess && <Alert variant="success">{t("common.success")}</Alert>}
          {patchMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
        </form>
      </CardContent>
    </Card>
  );
}
