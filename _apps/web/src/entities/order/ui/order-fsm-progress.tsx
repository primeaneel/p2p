"use client";

import * as React from "react";
import { useTranslation } from "react-i18next";

const FSM_STEPS = ["created", "processing", "awaiting_receipt", "paid"] as const;

const TERMINAL_NEGATIVE = new Set(["cancelled", "expired", "failed"]);

export function OrderFsmProgress({ status }: { status: string }) {
  const { t } = useTranslation();
  const normalized = status.toLowerCase();
  const isNegativeTerminal = TERMINAL_NEGATIVE.has(normalized);
  const isDispute = normalized === "dispute" || normalized === "disputed";
  const currentIndex = FSM_STEPS.indexOf(normalized as (typeof FSM_STEPS)[number]);

  return (
    <div className="space-y-1.5">
      <div className="grid grid-cols-4 gap-1.5">
        {FSM_STEPS.map((step, idx) => {
          const isCompleted = currentIndex >= idx && !isNegativeTerminal;
          const isCurrent = currentIndex === idx && !isNegativeTerminal;

          let barClass = "bg-white/10";
          if (isNegativeTerminal) {
            barClass = "bg-rose-500/40";
          } else if (isDispute && idx <= 2) {
            barClass = "bg-amber-400/70";
          } else if (isCompleted) {
            barClass = isCurrent ? "bg-sky-400" : "bg-emerald-400";
          }

          return (
            <div key={step} className="space-y-1">
              <div className={`h-1.5 w-full rounded-full transition-colors ${barClass}`} />
              <p className="truncate text-[10px] text-slate-400">{t(`orderStatus.${step}`)}</p>
            </div>
          );
        })}
      </div>
    </div>
  );
}
