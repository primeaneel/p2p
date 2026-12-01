"use client";

import {
  useCancelOrderEndpointV1UserOrdersOrderIdCancelPost,
  useCreateOrderEndpointV1UserOrdersCreatePost,
  useEstimateOrderV1UserOrdersQuotePost,
  useListOrdersEndpointV1UserOrdersGet,
  useParseQrV1UserOrdersParseQrPost,
} from "@generated/endpoints/user/user";
import {
  Alert,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Skeleton,
} from "@p2p/ui";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { OrderCard } from "@/entities/order";

export function UserView() {
  const { t } = useTranslation();
  const [qrPayload, setQrPayload] = React.useState("");
  const [amountRub, setAmountRub] = React.useState("1500.00");

  const ordersQuery = useListOrdersEndpointV1UserOrdersGet();
  const parseQrMutation = useParseQrV1UserOrdersParseQrPost();
  const quoteMutation = useEstimateOrderV1UserOrdersQuotePost();
  const createMutation = useCreateOrderEndpointV1UserOrdersCreatePost({
    mutation: {
      onSuccess: () => {
        void ordersQuery.refetch();
      },
    },
  });
  const cancelMutation = useCancelOrderEndpointV1UserOrdersOrderIdCancelPost({
    mutation: {
      onSuccess: () => {
        void ordersQuery.refetch();
      },
    },
  });

  const handleParseQr = () => {
    parseQrMutation.mutate({ data: { qr_payload: qrPayload } });
  };

  const handleQuote = () => {
    quoteMutation.mutate({ data: { amount_rub: amountRub } });
  };

  const handleCreateOrder = (e: React.FormEvent) => {
    e.preventDefault();
    createMutation.mutate({
      data: { qr_payload: qrPayload, amount_rub: amountRub },
    });
  };

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold text-white">{t("user.title")}</h1>
        <p className="text-sm text-slate-300">{t("user.subtitle")}</p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{t("user.createBtn")}</CardTitle>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleCreateOrder} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="qr-payload">{t("user.qrPayload")}</Label>
              <Input
                id="qr-payload"
                value={qrPayload}
                onChange={(e) => setQrPayload(e.target.value)}
                placeholder="https://qr.nspk.ru/..."
                required
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="amount-rub">{t("common.amountRub")}</Label>
              <Input
                id="amount-rub"
                value={amountRub}
                onChange={(e) => setAmountRub(e.target.value)}
                required
              />
            </div>

            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="glass"
                onClick={handleParseQr}
                disabled={!qrPayload || parseQrMutation.isPending}
              >
                {t("user.parseQr")}
              </Button>
              <Button
                type="button"
                variant="glass"
                onClick={handleQuote}
                disabled={!amountRub || quoteMutation.isPending}
              >
                {t("user.quoteBtn")}
              </Button>
              <Button type="submit" disabled={createMutation.isPending}>
                {createMutation.isPending ? t("common.loading") : t("user.createBtn")}
              </Button>
            </div>

            {quoteMutation.data && (
              <Alert variant="success">
                {t("common.rate")}: {quoteMutation.data.rate_locked} | {t("common.amountUsdt")}:{" "}
                {quoteMutation.data.total_user_usdt}
              </Alert>
            )}
            {parseQrMutation.data && <Alert>{JSON.stringify(parseQrMutation.data)}</Alert>}
            {createMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>{t("user.ordersList")}</CardTitle>
          <Button variant="ghost" size="sm" onClick={() => void ordersQuery.refetch()}>
            {t("common.refresh")}
          </Button>
        </CardHeader>
        <CardContent>
          {ordersQuery.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-16 w-full" />
            </div>
          ) : ordersQuery.data && ordersQuery.data.length > 0 ? (
            <div className="space-y-3">
              {ordersQuery.data.map((order) => (
                <OrderCard
                  key={order.order_id}
                  orderId={order.order_id}
                  status={order.status}
                  amountRub={order.amount_rub}
                  amountUsdt={order.total_user_usdt}
                  action={
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => cancelMutation.mutate({ orderId: order.order_id })}
                      disabled={cancelMutation.isPending}
                    >
                      {t("user.cancelOrder")}
                    </Button>
                  }
                />
              ))}
            </div>
          ) : (
            <p className="text-sm text-slate-400">{t("common.noData")}</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
