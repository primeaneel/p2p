"use client";

import {
  getGetMyOrdersV1TraderOrdersGetQueryKey,
  getGetOrderPoolV1TraderOrdersPoolGetQueryKey,
  getGetTraderProfileV1TraderMeGetQueryKey,
  useAcceptPoolOrderV1TraderOrdersOrderIdAcceptPost,
  useCancelAcceptedOrderV1TraderOrdersOrderIdCancelPost,
  useConfirmIPaidV1TraderOrdersOrderIdConfirmPaymentPost,
  useGetMyOrdersV1TraderOrdersGet,
  useGetOrderPoolV1TraderOrdersPoolGet,
  useGetTraderOrderQrV1TraderOrdersOrderIdQrGet,
  useGetTraderProfileV1TraderMeGet,
  useToggleTraderShiftV1TraderShiftPost,
  useUploadOrderReceiptV1TraderOrdersOrderIdReceiptPost,
} from "@generated/endpoints/trader/trader";
import type { TraderOrderSummaryResponse } from "@generated/model";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Separator,
  Skeleton,
  Switch,
  toast,
} from "@p2p/ui";
import { useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { useTranslation } from "react-i18next";
import { useCopyToClipboard } from "usehooks-ts";

import { OrderStatusBadge } from "@/entities/order";
import { getApiErrorMessage } from "@/shared/lib/error";
import { QrCodeSvg } from "@/shared/ui";

function TraderActiveOrderCard({
  order,
  onChanged,
}: {
  order: TraderOrderSummaryResponse;
  onChanged: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const [pdfFile, setPdfFile] = React.useState<File | null>(null);
  const [, copyToClipboard] = useCopyToClipboard();

  const isActionable = order.status === "processing" || order.status === "awaiting_receipt";
  const qrQuery = useGetTraderOrderQrV1TraderOrdersOrderIdQrGet(order.order_id, {
    query: { enabled: isActionable },
  });

  const confirmPaidMutation = useConfirmIPaidV1TraderOrdersOrderIdConfirmPaymentPost();
  const uploadReceiptMutation = useUploadOrderReceiptV1TraderOrdersOrderIdReceiptPost();
  const cancelMutation = useCancelAcceptedOrderV1TraderOrdersOrderIdCancelPost();

  const handleConfirmPaid = async () => {
    try {
      await confirmPaidMutation.mutateAsync({ orderId: order.order_id });
      await onChanged();
      toast.success(t("common.success"));
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleUploadReceipt = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pdfFile) return;
    try {
      await uploadReceiptMutation.mutateAsync({
        orderId: order.order_id,
        data: { file: pdfFile },
      });
      setPdfFile(null);
      await onChanged();
      toast.success(t("common.success"));
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleCancel = async () => {
    try {
      await cancelMutation.mutateAsync({ orderId: order.order_id });
      await onChanged();
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  return (
    <div className="space-y-3 rounded-control border border-glass-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <OrderStatusBadge status={order.status} />
          <span className="font-semibold tabular-nums">{order.amount_rub} RUB</span>
          <span className="text-xs text-muted-foreground tabular-nums">
            ({order.amount_usdt} USDT)
          </span>
        </div>
        <span className="font-mono text-xs text-muted-foreground">{order.order_id}</span>
      </div>

      {isActionable && qrQuery.data ? (
        <div className="flex flex-wrap items-center gap-4">
          <QrCodeSvg value={qrQuery.data.qr_payload} size={120} />
          <div className="min-w-48 flex-1 space-y-2 text-xs">
            <p className="break-all font-mono text-muted-foreground">{qrQuery.data.qr_payload}</p>
            <div className="flex flex-wrap gap-2">
              <Button asChild size="xs" variant="outline">
                <a href={qrQuery.data.deep_link} target="_blank" rel="noreferrer">
                  Deep link
                </a>
              </Button>
              <Button
                type="button"
                size="xs"
                variant="secondary"
                onClick={() => {
                  void copyToClipboard(qrQuery.data.qr_payload).then((copied) => {
                    if (copied) toast.success(t("common.copied"));
                  });
                }}
              >
                {t("common.copy")}
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      {isActionable ? (
        <div className="flex flex-wrap items-center gap-2">
          {order.status === "processing" ? (
            <>
              <Button
                type="button"
                size="xs"
                onClick={() => void handleConfirmPaid()}
                disabled={confirmPaidMutation.isPending}
              >
                {t("trader.confirmPaid")}
              </Button>
              <Button
                type="button"
                size="xs"
                variant="destructive"
                onClick={() => void handleCancel()}
                disabled={cancelMutation.isPending}
              >
                {t("common.cancel")}
              </Button>
            </>
          ) : null}

          <form
            onSubmit={(e) => void handleUploadReceipt(e)}
            className="flex flex-wrap items-center gap-2"
          >
            <input
              type="file"
              accept="application/pdf"
              className="text-xs"
              onChange={(e) => setPdfFile(e.target.files?.[0] ?? null)}
            />
            <Button
              type="submit"
              size="xs"
              variant="secondary"
              disabled={!pdfFile || uploadReceiptMutation.isPending}
            >
              {t("trader.submitReceipt")}
            </Button>
          </form>
        </div>
      ) : null}
    </div>
  );
}

/** Minimal Trader MVP workspace: shift toggle, FCFS order pool, QR payment & PDF receipt upload. */
export function TraderView() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();

  const profileQuery = useGetTraderProfileV1TraderMeGet();
  const isOnline = Boolean(profileQuery.data?.is_online);

  const shiftMutation = useToggleTraderShiftV1TraderShiftPost();
  const acceptMutation = useAcceptPoolOrderV1TraderOrdersOrderIdAcceptPost();

  const poolQuery = useGetOrderPoolV1TraderOrdersPoolGet(undefined, {
    query: { enabled: isOnline, refetchInterval: 4000 },
  });
  const myOrdersQuery = useGetMyOrdersV1TraderOrdersGet(
    { limit: 20 },
    { query: { refetchInterval: 4000 } },
  );

  const refreshTrader = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: getGetTraderProfileV1TraderMeGetQueryKey() }),
      queryClient.invalidateQueries({ queryKey: getGetOrderPoolV1TraderOrdersPoolGetQueryKey() }),
      queryClient.invalidateQueries({
        queryKey: getGetMyOrdersV1TraderOrdersGetQueryKey({ limit: 20 }),
      }),
    ]);
  };

  const handleToggleShift = async (checked: boolean) => {
    try {
      await shiftMutation.mutateAsync({ data: { is_online: checked } });
      await refreshTrader();
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleAccept = async (orderId: string) => {
    try {
      await acceptMutation.mutateAsync({ orderId });
      await refreshTrader();
      toast.success(t("common.success"));
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-4">
          <div>
            <CardTitle>{t("trader.title")}</CardTitle>
            <CardDescription>
              {profileQuery.data
                ? `${profileQuery.data.name} · ${profileQuery.data.available_usdt} / ${profileQuery.data.frozen_usdt} USDT`
                : t("trader.subtitle")}
            </CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant={isOnline ? "success" : "outline"}>
              {isOnline ? t("trader.online") : t("trader.offline")}
            </Badge>
            <Switch
              checked={isOnline}
              aria-label={t("trader.toggleShift")}
              disabled={shiftMutation.isPending || profileQuery.isLoading}
              onCheckedChange={(checked) => void handleToggleShift(checked)}
            />
          </div>
        </CardHeader>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">{t("trader.poolTitle")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {!isOnline ? (
            <p className="text-sm text-muted-foreground">{t("trader.offline")}</p>
          ) : poolQuery.isLoading ? (
            <Skeleton className="h-14 w-full" />
          ) : !poolQuery.data?.length ? (
            <p className="text-sm text-muted-foreground">{t("common.noData")}</p>
          ) : (
            poolQuery.data.map((order, idx) => (
              <React.Fragment key={order.order_id}>
                {idx > 0 ? <Separator /> : null}
                <div className="flex items-center justify-between gap-2 py-1">
                  <div>
                    <span className="font-semibold tabular-nums">{order.amount_rub} RUB</span>
                    <span className="ml-2 text-xs text-muted-foreground tabular-nums">
                      ({order.amount_usdt} USDT)
                    </span>
                  </div>
                  <Button
                    type="button"
                    size="xs"
                    onClick={() => void handleAccept(order.order_id)}
                    disabled={acceptMutation.isPending}
                  >
                    {t("trader.accept")}
                  </Button>
                </div>
              </React.Fragment>
            ))
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">{t("trader.myOrdersTitle")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {myOrdersQuery.isLoading ? (
            <Skeleton className="h-20 w-full" />
          ) : !myOrdersQuery.data?.length ? (
            <p className="text-sm text-muted-foreground">{t("common.noData")}</p>
          ) : (
            myOrdersQuery.data.map((order) => (
              <TraderActiveOrderCard key={order.order_id} order={order} onChanged={refreshTrader} />
            ))
          )}
        </CardContent>
      </Card>
    </div>
  );
}
