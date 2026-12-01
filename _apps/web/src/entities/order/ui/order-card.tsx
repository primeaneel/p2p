import { Badge } from "@p2p/ui";
import * as React from "react";

export interface OrderCardProps {
  orderId: string;
  status: string;
  amountRub: string;
  amountUsdt: string;
  action?: React.ReactNode;
}

export function OrderCard({ orderId, status, amountRub, amountUsdt, action }: OrderCardProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-white/10 bg-white/5 p-4 backdrop-blur-md">
      <div className="space-y-1">
        <div className="flex items-center gap-2">
          <span className="font-mono text-xs text-slate-300">{orderId}</span>
          <Badge>{status}</Badge>
        </div>
        <p className="text-sm text-white">
          {amountRub} RUB → {amountUsdt} USDT
        </p>
      </div>
      {action}
    </div>
  );
}
