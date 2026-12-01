"use client";

import { Badge } from "@p2p/ui";
import { Clock } from "lucide-react";
import * as React from "react";
import { useTranslation } from "react-i18next";

let currentNow = 0;
const subscribers = new Set<() => void>();
let intervalHandle: number | null = null;

function subscribeNow(listener: () => void) {
  subscribers.add(listener);
  if (typeof window !== "undefined" && intervalHandle === null) {
    currentNow = Date.now();
    intervalHandle = window.setInterval(() => {
      currentNow = Date.now();
      for (const cb of subscribers) {
        cb();
      }
    }, 1000);
  }
  return () => {
    subscribers.delete(listener);
    if (subscribers.size === 0 && intervalHandle !== null && typeof window !== "undefined") {
      window.clearInterval(intervalHandle);
      intervalHandle = null;
    }
  };
}

function getNowSnapshot(): number {
  if (typeof window === "undefined") return 0;
  if (currentNow === 0) {
    currentNow = Date.now();
  }
  return currentNow;
}

function formatDuration(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function OrderTtlTimer({ expiresAt }: { expiresAt?: string | null }) {
  const { t } = useTranslation();
  const now = React.useSyncExternalStore(subscribeNow, getNowSnapshot, () => 0);

  if (!expiresAt || now === 0) return null;

  const targetMs = Date.parse(expiresAt);
  if (Number.isNaN(targetMs)) return null;

  const remaining = Math.max(0, Math.floor((targetMs - now) / 1000));
  const isExpired = remaining <= 0;

  return (
    <Badge variant={isExpired ? "destructive" : "default"} className="gap-1 font-mono text-xs">
      <Clock className="h-3 w-3" />
      {isExpired ? t("user.expired") : formatDuration(remaining)}
    </Badge>
  );
}
