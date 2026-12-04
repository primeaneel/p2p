"use client";

import { Badge } from "@p2p/ui";
import { useTranslation } from "react-i18next";

const STATUS_VARIANTS: Record<
  string,
  "success" | "secondary" | "destructive" | "outline" | "warning"
> = {
  paid: "success",
  processing: "secondary",
  awaiting_receipt: "warning",
  on_hold: "warning",
  dispute: "destructive",
  created: "outline",
  expired: "outline",
  canceled: "outline",
};

/** Compact badge displaying canonical OrderStatus with semantic color variant. */
export function OrderStatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  const variant = STATUS_VARIANTS[status] ?? "outline";
  const label = t(`orderStatus.${status}`, { defaultValue: status });
  return <Badge variant={variant}>{label}</Badge>;
}
