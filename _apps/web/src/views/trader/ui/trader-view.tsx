"use client";

import {
  getGetTraderProfileV1TraderMeGetQueryKey,
  useAcceptPoolOrderV1TraderOrdersOrderIdAcceptPost,
  useCancelAcceptedOrderV1TraderOrdersOrderIdCancelPost,
  useConfirmIPaidV1TraderOrdersOrderIdAwaitingReceiptPost,
  useGetMyOrdersV1TraderOrdersGet,
  useGetOrderPoolV1TraderOrdersPoolGet,
  useGetTraderProfileV1TraderMeGet,
  useToggleTraderShiftV1TraderShiftPost,
} from "@generated/endpoints/trader/trader";
import type { TraderProfileResponse } from "@generated/model";
import { Badge, Button, Card, CardContent, CardHeader, CardTitle, Skeleton, Switch } from "@p2p/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { OrderCard } from "@/entities/order";
import { TraderBanksCard } from "@/features/trader-banks";
import { TraderDisputeDialog } from "@/features/trader-dispute";
import { TraderReceiptUploadDialog } from "@/features/trader-receipt-upload";
import { TraderSecurityCard } from "@/features/trader-security";
import { useThrottledCallback } from "@/shared/lib/timing";

export function TraderView() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();

  const profileQuery = useGetTraderProfileV1TraderMeGet();
  const isOnline = Boolean(profileQuery.data?.is_online);

  const poolQuery = useGetOrderPoolV1TraderOrdersPoolGet(undefined, {
    query: {
      refetchInterval: isOnline ? 5000 : false,
    },
  });
  const myOrdersQuery = useGetMyOrdersV1TraderOrdersGet(undefined, {
    query: {
      refetchInterval: 5000,
    },
  });

  const toggleShiftMutation = useToggleTraderShiftV1TraderShiftPost({
    mutation: {
      onMutate: async ({ data }) => {
        const queryKey = getGetTraderProfileV1TraderMeGetQueryKey();
        await queryClient.cancelQueries({ queryKey });
        const previous = queryClient.getQueryData<TraderProfileResponse>(queryKey);
        if (previous) {
          queryClient.setQueryData<TraderProfileResponse>(queryKey, {
            ...previous,
            is_online: data.is_online,
          });
        }
        return { previous };
      },
      onError: (_err, _vars, context) => {
        if (context?.previous) {
          queryClient.setQueryData(getGetTraderProfileV1TraderMeGetQueryKey(), context.previous);
        }
      },
      onSettled: () => {
        void queryClient.invalidateQueries({
          queryKey: getGetTraderProfileV1TraderMeGetQueryKey(),
        });
      },
    },
  });

  const throttledPoolRefresh = useThrottledCallback(() => {
    void poolQuery.refetch();
  }, 1000);

  const acceptMutation = useAcceptPoolOrderV1TraderOrdersOrderIdAcceptPost({
    mutation: {
      onSuccess: () => {
        void poolQuery.refetch();
        void myOrdersQuery.refetch();
      },
    },
  });

  const awaitingReceiptMutation = useConfirmIPaidV1TraderOrdersOrderIdAwaitingReceiptPost({
    mutation: {
      onSuccess: () => {
        void myOrdersQuery.refetch();
      },
    },
  });

  const cancelOrderMutation = useCancelAcceptedOrderV1TraderOrdersOrderIdCancelPost({
    mutation: {
      onSuccess: () => {
        void myOrdersQuery.refetch();
        void poolQuery.refetch();
      },
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-bold text-white">{t("trader.title")}</h1>
          <p className="text-sm text-slate-300">{t("trader.subtitle")}</p>
        </div>

        <div className="flex items-center gap-3">
          <Badge variant={isOnline ? "success" : "secondary"}>
            {isOnline ? t("trader.online") : t("trader.offline")}
          </Badge>
          <Switch
            checked={isOnline}
            disabled={toggleShiftMutation.isPending}
            onCheckedChange={(checked) =>
              toggleShiftMutation.mutate({ data: { is_online: checked } })
            }
            aria-label={t("trader.toggleShift")}
          />
        </div>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>{t("trader.poolTitle")}</CardTitle>
          <Button variant="ghost" size="sm" onClick={throttledPoolRefresh}>
            {t("common.refresh")}
          </Button>
        </CardHeader>
        <CardContent>
          {poolQuery.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-20 w-full" />
              <Skeleton className="h-20 w-full" />
            </div>
          ) : poolQuery.data && poolQuery.data.length > 0 ? (
            <div className="space-y-3">
              {poolQuery.data.map((order) => (
                <OrderCard
                  key={order.order_id}
                  orderId={order.order_id}
                  status={order.status}
                  amountRub={order.amount_rub}
                  amountUsdt={order.amount_usdt}
                  action={
                    <Button
                      size="sm"
                      onClick={() => acceptMutation.mutate({ orderId: order.order_id })}
                      disabled={acceptMutation.isPending}
                    >
                      {t("trader.accept")}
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

      <Card>
        <CardHeader>
          <CardTitle>{t("trader.myOrdersTitle")}</CardTitle>
        </CardHeader>
        <CardContent>
          {myOrdersQuery.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-20 w-full" />
              <Skeleton className="h-20 w-full" />
            </div>
          ) : myOrdersQuery.data && myOrdersQuery.data.length > 0 ? (
            <div className="space-y-3">
              {myOrdersQuery.data.map((order) => (
                <OrderCard
                  key={order.order_id}
                  orderId={order.order_id}
                  status={order.status}
                  amountRub={order.amount_rub}
                  amountUsdt={order.amount_usdt}
                  action={
                    <>
                      {order.status === "processing" && (
                        <>
                          <Button
                            size="sm"
                            variant="glass"
                            onClick={() =>
                              awaitingReceiptMutation.mutate({ orderId: order.order_id })
                            }
                            disabled={awaitingReceiptMutation.isPending}
                          >
                            {t("trader.confirmPaid")}
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => cancelOrderMutation.mutate({ orderId: order.order_id })}
                            disabled={cancelOrderMutation.isPending}
                          >
                            {t("common.cancel")}
                          </Button>
                        </>
                      )}
                      {(order.status === "processing" || order.status === "awaiting_receipt") && (
                        <TraderReceiptUploadDialog
                          orderId={order.order_id}
                          onUploaded={() => void myOrdersQuery.refetch()}
                        />
                      )}
                      {order.status !== "cancelled" && order.status !== "expired" && (
                        <TraderDisputeDialog
                          orderId={order.order_id}
                          status={order.status}
                          onOrderUpdated={() => void myOrdersQuery.refetch()}
                        />
                      )}
                    </>
                  }
                />
              ))}
            </div>
          ) : (
            <p className="text-sm text-slate-400">{t("common.noData")}</p>
          )}
        </CardContent>
      </Card>

      <TraderBanksCard />

      <TraderSecurityCard />
    </div>
  );
}
