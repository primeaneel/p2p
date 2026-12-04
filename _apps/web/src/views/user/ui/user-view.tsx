"use client";

import {
  getListOrdersEndpointV1UserOrdersGetQueryKey,
  useCancelOrderEndpointV1UserOrdersOrderIdCancelPost,
  useCreateOrderEndpointV1UserOrdersPost,
  useDisputeOrderEndpointV1UserOrdersOrderIdDisputePost,
  useEstimateOrderV1UserOrdersEstimatePost,
  useListOrdersEndpointV1UserOrdersGet,
  useParseQrV1UserOrdersParseQrPost,
} from "@generated/endpoints/user/user";
import type { EstimateOrderResponse, ParseQrResponse } from "@generated/model";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Separator,
  Skeleton,
  toast,
} from "@p2p/ui";
import { useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { OrderStatusBadge } from "@/entities/order";
import { QrScanner } from "@/features/qr-scanner";
import { UsdtRubRate } from "@/features/usdt-rub-rate";
import { getApiErrorMessage } from "@/shared/lib/error";

const ACTIVE_STATUSES = new Set([
  "created",
  "processing",
  "awaiting_receipt",
  "on_hold",
  "dispute",
]);

/** Minimal User flow: scan/paste QR, parse, estimate USDT quote, create and track orders. */
export function UserView() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();

  const [qrPayload, setQrPayload] = React.useState("");
  const [amountRub, setAmountRub] = React.useState("");
  const [parsedQr, setParsedQr] = React.useState<ParseQrResponse | null>(null);
  const [quote, setQuote] = React.useState<EstimateOrderResponse | null>(null);

  const parseMutation = useParseQrV1UserOrdersParseQrPost();
  const estimateMutation = useEstimateOrderV1UserOrdersEstimatePost();
  const createMutation = useCreateOrderEndpointV1UserOrdersPost();
  const cancelMutation = useCancelOrderEndpointV1UserOrdersOrderIdCancelPost();
  const disputeMutation = useDisputeOrderEndpointV1UserOrdersOrderIdDisputePost();

  const ordersQuery = useListOrdersEndpointV1UserOrdersGet(
    { limit: 20 },
    {
      query: {
        refetchInterval: (q) =>
          q.state.data?.some((o) => ACTIVE_STATUSES.has(o.status)) ? 4000 : false,
      },
    },
  );

  const handleParseQr = async (payloadOverride?: string) => {
    const target = (payloadOverride ?? qrPayload).trim();
    if (!target) return;
    try {
      const parsed = await parseMutation.mutateAsync({ data: { qr_payload: target } });
      setParsedQr(parsed);
      if (parsed.amount_rub) {
        setAmountRub(parsed.amount_rub);
        const estimated = await estimateMutation.mutateAsync({
          data: { amount_rub: parsed.amount_rub },
        });
        setQuote(estimated);
      }
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleEstimate = async () => {
    const amount = amountRub.trim();
    if (!amount) return;
    try {
      const estimated = await estimateMutation.mutateAsync({ data: { amount_rub: amount } });
      setQuote(estimated);
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleCreateOrder = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await createMutation.mutateAsync({
        data: { qr_payload: qrPayload.trim(), amount_rub: amountRub.trim() },
      });
      setQrPayload("");
      setAmountRub("");
      setParsedQr(null);
      setQuote(null);
      await queryClient.invalidateQueries({
        queryKey: getListOrdersEndpointV1UserOrdersGetQueryKey({ limit: 20 }),
      });
      toast.success(t("common.success"));
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleCancel = async (orderId: string) => {
    try {
      await cancelMutation.mutateAsync({ orderId });
      await queryClient.invalidateQueries({
        queryKey: getListOrdersEndpointV1UserOrdersGetQueryKey({ limit: 20 }),
      });
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleDispute = async (orderId: string) => {
    try {
      await disputeMutation.mutateAsync({
        orderId,
        data: { reason: "Payment check required" },
      });
      await queryClient.invalidateQueries({
        queryKey: getListOrdersEndpointV1UserOrdersGetQueryKey({ limit: 20 }),
      });
      toast.success(t("common.success"));
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle>{t("user.title")}</CardTitle>
            <CardDescription>{t("user.subtitle")}</CardDescription>
          </div>
          <UsdtRubRate variant="badge" />
        </CardHeader>
        <CardContent>
          <form onSubmit={(e) => void handleCreateOrder(e)} className="space-y-4">
            <QrScanner
              value={qrPayload}
              onChange={(val) => {
                setQrPayload(val);
                setParsedQr(null);
              }}
              onDetected={(val) => void handleParseQr(val)}
            />

            <div className="flex flex-wrap items-end gap-2">
              <div className="min-w-40 flex-1 space-y-1.5">
                <Label htmlFor="amount-rub">{t("common.amountRub")}</Label>
                <Input
                  id="amount-rub"
                  value={amountRub}
                  onChange={(e) => {
                    setAmountRub(e.target.value);
                    setQuote(null);
                  }}
                  placeholder="1500.00"
                  required
                />
              </div>
              <Button
                type="button"
                variant="outline"
                onClick={() => void handleParseQr()}
                disabled={!qrPayload.trim() || parseMutation.isPending}
              >
                {t("user.parseQr")}
              </Button>
              <Button
                type="button"
                variant="secondary"
                onClick={() => void handleEstimate()}
                disabled={!amountRub.trim() || estimateMutation.isPending}
              >
                {t("user.quoteBtn")}
              </Button>
            </div>

            {parsedQr?.merchant_name || parsedQr?.bank_name ? (
              <p className="text-xs text-muted-foreground">
                {[parsedQr.merchant_name, parsedQr.bank_name].filter(Boolean).join(" · ")}
              </p>
            ) : null}

            {quote ? (
              <div className="rounded-control border border-glass-border p-3 text-xs">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">{t("common.rate")}</span>
                  <span className="font-mono">{quote.rate_locked}</span>
                </div>
                <div className="mt-1 flex justify-between">
                  <span className="text-muted-foreground">{t("common.amountUsdt")}</span>
                  <span className="font-semibold tabular-nums">{quote.total_user_usdt}</span>
                </div>
              </div>
            ) : null}

            <Button
              type="submit"
              className="w-full"
              disabled={!qrPayload.trim() || !amountRub.trim() || createMutation.isPending}
            >
              {t("user.createBtn")}
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">{t("user.ordersList")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {ordersQuery.isLoading ? (
            <Skeleton className="h-16 w-full" />
          ) : !ordersQuery.data?.length ? (
            <p className="text-sm text-muted-foreground">{t("common.noData")}</p>
          ) : (
            ordersQuery.data.map((order, idx) => (
              <React.Fragment key={order.order_id}>
                {idx > 0 ? <Separator /> : null}
                <div className="flex flex-wrap items-center justify-between gap-2 py-1">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <OrderStatusBadge status={order.status} />
                      <span className="font-semibold tabular-nums">{order.amount_rub} RUB</span>
                      <span className="text-xs text-muted-foreground tabular-nums">
                        ({order.total_user_usdt} USDT)
                      </span>
                    </div>
                    <p className="font-mono text-xs text-muted-foreground">{order.order_id}</p>
                  </div>

                  <div className="flex items-center gap-2">
                    {order.receipt_url ? (
                      <Button asChild size="xs" variant="outline">
                        <a href={order.receipt_url} target="_blank" rel="noreferrer">
                          {t("user.downloadReceipt")}
                        </a>
                      </Button>
                    ) : null}
                    {order.status === "created" ? (
                      <Button
                        type="button"
                        size="xs"
                        variant="destructive"
                        onClick={() => void handleCancel(order.order_id)}
                        disabled={cancelMutation.isPending}
                      >
                        {t("user.cancelOrder")}
                      </Button>
                    ) : null}
                    {order.status === "paid" || order.status === "awaiting_receipt" ? (
                      <Button
                        type="button"
                        size="xs"
                        variant="ghost"
                        onClick={() => void handleDispute(order.order_id)}
                        disabled={disputeMutation.isPending}
                      >
                        {t("user.disputeOrder")}
                      </Button>
                    ) : null}
                  </div>
                </div>
              </React.Fragment>
            ))
          )}
        </CardContent>
      </Card>
    </div>
  );
}
