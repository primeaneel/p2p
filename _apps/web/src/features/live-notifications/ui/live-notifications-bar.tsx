"use client";

import { useListOrdersEndpointV1UserOrdersGet } from "@generated/endpoints/user/user";
import { Badge } from "@p2p/ui";
import { Bell, X } from "lucide-react";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";

interface ToastItem {
  id: string;
  orderId: string;
  status: string;
}

const EMPTY_TOASTS: ToastItem[] = [];
let toastStore: ToastItem[] = EMPTY_TOASTS;
const toastListeners = new Set<() => void>();

function emitToasts() {
  for (const listener of toastListeners) {
    listener();
  }
}

function subscribeToasts(listener: () => void) {
  toastListeners.add(listener);
  return () => toastListeners.delete(listener);
}

function getToastSnapshot(): ToastItem[] {
  return toastStore;
}

function pushToasts(items: ToastItem[]) {
  toastStore = [...items, ...toastStore].slice(0, 4);
  emitToasts();
}

function dismissToast(id: string) {
  toastStore = toastStore.filter((item) => item.id !== id);
  emitToasts();
}

export function LiveNotificationsBar() {
  const { t } = useTranslation();
  const { accessToken } = useAuth();
  const toasts = React.useSyncExternalStore(subscribeToasts, getToastSnapshot, () => EMPTY_TOASTS);
  const prevStatusesRef = React.useRef<Map<string, string>>(new Map());
  const initializedRef = React.useRef(false);

  const ordersQuery = useListOrdersEndpointV1UserOrdersGet(undefined, {
    query: {
      enabled: Boolean(accessToken),
      refetchInterval: accessToken ? 8000 : false,
    },
  });

  React.useEffect(() => {
    const orders = ordersQuery.data;
    if (!orders) return;

    if (!initializedRef.current) {
      for (const order of orders) {
        prevStatusesRef.current.set(order.order_id, order.status);
      }
      initializedRef.current = true;
      return;
    }

    const nextToasts: ToastItem[] = [];
    for (const order of orders) {
      const prev = prevStatusesRef.current.get(order.order_id);
      if (prev && prev !== order.status) {
        nextToasts.push({
          id: `${order.order_id}-${order.status}-${Date.now()}`,
          orderId: order.order_id,
          status: order.status,
        });
      }
      prevStatusesRef.current.set(order.order_id, order.status);
    }

    if (nextToasts.length > 0) {
      pushToasts(nextToasts);
    }
  }, [ordersQuery.data]);

  React.useEffect(() => {
    if (toasts.length === 0) return;
    const oldest = toasts[toasts.length - 1];
    const timer = window.setTimeout(() => {
      dismissToast(oldest.id);
    }, 6000);
    return () => window.clearTimeout(timer);
  }, [toasts]);

  if (toasts.length === 0) return null;

  return (
    <div
      aria-live="polite"
      className="fixed right-4 top-20 z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2"
    >
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className="flex items-start justify-between gap-3 rounded-2xl border border-sky-400/30 bg-slate-950/80 p-3 text-xs text-white shadow-xl backdrop-blur-xl"
        >
          <div className="flex items-start gap-2">
            <Bell className="mt-0.5 size-4 shrink-0 text-sky-300" />
            <div className="space-y-1">
              <p className="font-medium">{t("notifications.orderUpdated")}</p>
              <div className="flex items-center gap-1.5">
                <span className="font-mono text-[11px] text-slate-300">
                  {toast.orderId.slice(0, 12)}
                </span>
                <Badge>{toast.status}</Badge>
              </div>
            </div>
          </div>
          <button
            type="button"
            aria-label={t("common.cancel")}
            onClick={() => dismissToast(toast.id)}
            className="rounded-lg p-1 text-slate-400 hover:bg-white/10 hover:text-white"
          >
            <X className="size-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
