"use client";

import {
  getListOrdersEndpointV1UserOrdersGetQueryKey,
  useCancelOrderEndpointV1UserOrdersOrderIdCancelPost,
  useCreateOrderEndpointV1UserOrdersCreatePost,
  useEstimateOrderV1UserOrdersQuotePost,
  useListOrdersEndpointV1UserOrdersGet,
  useParseQrV1UserOrdersParseQrPost,
} from "@generated/endpoints/user/user";
import type { UserOrderDetailResponse } from "@generated/model";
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
import { useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { OrderCard } from "@/entities/order";
import { OrderDisputeDialog } from "@/features/order-dispute";
import { QrScanner } from "@/features/qr-scanner";
import { useDebouncedValue, useThrottledCallback } from "@/shared/lib/timing";
import { paginateItems, PaginationControls } from "@/shared/ui/pagination-controls";

const ACTIVE_ORDER_STATUSES = new Set(["created", "processing", "awaiting_receipt"]);
const CANCELLABLE_STATUSES = new Set(["created", "processing"]);

export function UserView() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [qrPayload, setQrPayload] = React.useState("");
  const [amountRub, setAmountRub] = React.useState("1500.00");
  const [orderSearch, setOrderSearch] = React.useState("");
  const [ordersPage, setOrdersPage] = React.useState(1);
  const debouncedSearch = useDebouncedValue(orderSearch, 300);

  const ordersQuery = useListOrdersEndpointV1UserOrdersGet(undefined, {
    query: {
      refetchInterval: (query) => {
        const list = query.state.data;
        if (!list) return false;
        return list.some((o) => ACTIVE_ORDER_STATUSES.has(o.status.toLowerCase())) ? 5000 : false;
      },
    },
  });
  const parseQrMutation = useParseQrV1UserOrdersParseQrPost({
    mutation: {
      onSuccess: (data) => {
        if (data.amount_rub) {
          setAmountRub(data.amount_rub);
        }
      },
    },
  });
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
      onMutate: async ({ orderId }) => {
        const queryKey = getListOrdersEndpointV1UserOrdersGetQueryKey();
        await queryClient.cancelQueries({ queryKey });
        const previous = queryClient.getQueryData<UserOrderDetailResponse[]>(queryKey);
        if (previous) {
          queryClient.setQueryData<UserOrderDetailResponse[]>(
            queryKey,
            previous.map((o) => (o.order_id === orderId ? { ...o, status: "cancelled" } : o)),
          );
        }
        return { previous };
      },
      onError: (_err, _vars, context) => {
        if (context?.previous) {
          queryClient.setQueryData(
            getListOrdersEndpointV1UserOrdersGetQueryKey(),
            context.previous,
          );
        }
      },
      onSettled: () => {
        void queryClient.invalidateQueries({
          queryKey: getListOrdersEndpointV1UserOrdersGetQueryKey(),
        });
      },
    },
  });

  const throttledRefresh = useThrottledCallback(() => {
    void ordersQuery.refetch();
  }, 1000);

  const filteredOrders = React.useMemo(() => {
    const list = ordersQuery.data ?? [];
    const q = debouncedSearch.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (o) =>
        o.order_id.toLowerCase().includes(q) ||
        o.status.toLowerCase().includes(q) ||
        o.amount_rub.toLowerCase().includes(q),
    );
  }, [ordersQuery.data, debouncedSearch]);

  const {
    pageItems: pagedOrders,
    totalPages: totalOrderPages,
    safePage: safeOrderPage,
  } = paginateItems(filteredOrders, ordersPage, 5);

  const handleQrDetected = React.useCallback(
    (payload: string) => {
      setQrPayload(payload);
      parseQrMutation.mutate({ data: { qr_payload: payload } });
    },
    [parseQrMutation],
  );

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
            <QrScanner onDetected={handleQrDetected} />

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
            {parseQrMutation.data && (
              <Alert>
                <div className="space-y-1 text-xs">
                  {parseQrMutation.data.merchant_name && (
                    <p>
                      <span className="text-slate-400">{t("user.merchant")}:</span>{" "}
                      {parseQrMutation.data.merchant_name}
                    </p>
                  )}
                  {parseQrMutation.data.bank_name && (
                    <p>
                      <span className="text-slate-400">{t("user.bank")}:</span>{" "}
                      {parseQrMutation.data.bank_name}
                    </p>
                  )}
                  {parseQrMutation.data.amount_rub && (
                    <p>
                      <span className="text-slate-400">{t("common.amountRub")}:</span>{" "}
                      {parseQrMutation.data.amount_rub} RUB
                    </p>
                  )}
                  {parseQrMutation.data.payment_purpose && (
                    <p>
                      <span className="text-slate-400">{t("user.purpose")}:</span>{" "}
                      {parseQrMutation.data.payment_purpose}
                    </p>
                  )}
                </div>
              </Alert>
            )}
            {createMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-wrap flex-row items-center justify-between gap-2">
          <CardTitle>{t("user.ordersList")}</CardTitle>
          <div className="flex items-center gap-2">
            <Input
              value={orderSearch}
              onChange={(e) => {
                setOrderSearch(e.target.value);
                setOrdersPage(1);
              }}
              placeholder={t("common.searchPlaceholder")}
              className="h-8 w-44 text-xs"
            />
            <Button variant="ghost" size="sm" onClick={throttledRefresh}>
              {t("common.refresh")}
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          {ordersQuery.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-16 w-full" />
            </div>
          ) : pagedOrders.length > 0 ? (
            <div className="space-y-3">
              {pagedOrders.map((order) => (
                <OrderCard
                  key={order.order_id}
                  orderId={order.order_id}
                  status={order.status}
                  amountRub={order.amount_rub}
                  amountUsdt={order.total_user_usdt}
                  rateLocked={order.rate_locked}
                  expiresAt={order.expires_at}
                  receiptUrl={order.receipt_url}
                  action={
                    <>
                      {CANCELLABLE_STATUSES.has(order.status.toLowerCase()) && (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => cancelMutation.mutate({ orderId: order.order_id })}
                          disabled={cancelMutation.isPending}
                        >
                          {t("user.cancelOrder")}
                        </Button>
                      )}
                      {order.status.toLowerCase() !== "cancelled" &&
                        order.status.toLowerCase() !== "expired" && (
                          <OrderDisputeDialog
                            orderId={order.order_id}
                            status={order.status}
                            onOrderUpdated={() => void ordersQuery.refetch()}
                          />
                        )}
                    </>
                  }
                />
              ))}
              <PaginationControls
                page={safeOrderPage}
                totalPages={totalOrderPages}
                totalItems={filteredOrders.length}
                onPageChange={setOrdersPage}
              />
            </div>
          ) : (
            <p className="text-sm text-slate-400">{t("common.noData")}</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
