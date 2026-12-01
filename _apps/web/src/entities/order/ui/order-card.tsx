"use client";

import { Badge, Button } from "@p2p/ui";
import { FileDown } from "lucide-react";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { OrderFsmProgress } from "./order-fsm-progress";
import { OrderTtlTimer } from "./order-ttl-timer";

export interface OrderCardProps {
  orderId: string;
  status: string;
  amountRub: string;
  amountUsdt: string;
  rateLocked?: string;
  expiresAt?: string | null;
  receiptUrl?: string | null;
  action?: React.ReactNode;
}

const ACTIVE_TTL_STATUSES = new Set(["created", "processing", "awaiting_receipt"]);

export function OrderCard({
  orderId,
  status,
  amountRub,
  amountUsdt,
  rateLocked,
  expiresAt,
  receiptUrl,
  action,
}: OrderCardProps) {
  const { t } = useTranslation();
  const showTtl = Boolean(expiresAt) && ACTIVE_TTL_STATUSES.has(status.toLowerCase());

  return (
    <div className="space-y-3 rounded-xl border border-white/10 bg-white/5 p-4 backdrop-blur-md">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs text-slate-300">{orderId}</span>
            <Badge>{status}</Badge>
            {showTtl && <OrderTtlTimer expiresAt={expiresAt} />}
          </div>
          <p className="text-sm text-white">
            {amountRub} RUB → {amountUsdt} USDT
            {rateLocked ? (
              <span className="ml-2 text-xs text-slate-400">
                ({t("common.rate")}: {rateLocked})
              </span>
            ) : null}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {receiptUrl && (
            <Button asChild size="sm" variant="glass">
              <a href={receiptUrl} target="_blank" rel="noopener noreferrer">
                <FileDown className="mr-1.5 h-3.5 w-3.5" />
                {t("user.downloadReceipt")}
              </a>
            </Button>
          )}
          {action}
        </div>
      </div>

      <OrderFsmProgress status={status} />
    </div>
  );
}
