"use client";

import { useGetUsdtRubRateV1RatesUsdtRubGet } from "@generated/endpoints/rates/rates";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Skeleton,
} from "@p2p/ui";
import { RefreshCw, TrendingUp } from "lucide-react";
import { useTranslation } from "react-i18next";

export interface UsdtRubRateProps {
  /** Compact header pill ("badge") or detailed dashboard block ("card"). */
  variant?: "badge" | "card";
  /** Auto-refresh interval in milliseconds (set to false to disable polling). */
  refetchIntervalMs?: number | false;
  className?: string;
}

/** Trim trailing zeros past 2 decimal places using string operations only (no float arithmetic). */
export function formatRateString(raw: string): string {
  const trimmed = raw.trim();
  const dotIndex = trimmed.indexOf(".");
  if (dotIndex === -1) return trimmed;

  const intPart = trimmed.slice(0, dotIndex);
  const fracPart = trimmed.slice(dotIndex + 1);
  const significantFrac = fracPart.replace(/0+$/, "");
  const displayFrac =
    significantFrac.length >= 2 ? significantFrac : fracPart.slice(0, 2).padEnd(2, "0");
  return `${intPart}.${displayFrac}`;
}

function extractIsoUtcTime(isoString?: string): string | null {
  if (!isoString) return null;
  const match = /T(\d{2}:\d{2}:\d{2})/.exec(isoString);
  return match ? `${match[1]} UTC` : null;
}

/** Displays the live USDT/RUB reference rate from `/v1/rates/usdt-rub`. */
export function UsdtRubRate({
  variant = "badge",
  refetchIntervalMs = 15_000,
  className,
}: UsdtRubRateProps) {
  const { t } = useTranslation();

  const rateQuery = useGetUsdtRubRateV1RatesUsdtRubGet({
    query: {
      refetchInterval: refetchIntervalMs,
      staleTime: 10_000,
      retry: false,
    },
  });

  const formattedRate = rateQuery.data?.rate ? formatRateString(rateQuery.data.rate) : null;
  const updatedTime = extractIsoUtcTime(rateQuery.data?.updated_at);

  if (variant === "badge") {
    if (rateQuery.isLoading) {
      return <Skeleton aria-label={t("rate.loading")} className="h-6 w-28 rounded-badge" />;
    }

    if (!formattedRate) {
      return (
        <Badge variant="outline" className={className} title={t("rate.unavailable")}>
          <TrendingUp className="size-3" />
          <span>{t("rate.pair")} —</span>
        </Badge>
      );
    }

    return (
      <Badge
        variant="glass"
        className={className ? `font-mono tabular-nums ${className}` : "font-mono tabular-nums"}
        title={t("rate.title")}
      >
        <TrendingUp className="size-3 text-primary" />
        <span>
          {t("rate.pair")} {formattedRate}
        </span>
      </Badge>
    );
  }

  return (
    <Card className={className}>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle className="flex items-center gap-2 text-base">
            <TrendingUp className="size-4 text-primary" />
            <span>{t("rate.title")}</span>
          </CardTitle>
          <CardDescription className="text-xs">{t("rate.subtitle")}</CardDescription>
        </div>

        <Button
          type="button"
          size="xs"
          variant="ghost"
          aria-label={t("common.refresh")}
          onClick={() => void rateQuery.refetch()}
          disabled={rateQuery.isFetching}
        >
          <RefreshCw className={`size-3.5 ${rateQuery.isFetching ? "animate-spin" : ""}`} />
          <span>{t("common.refresh")}</span>
        </Button>
      </CardHeader>

      <CardContent>
        {rateQuery.isLoading ? (
          <Skeleton aria-label={t("rate.loading")} className="h-8 w-44" />
        ) : formattedRate ? (
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="font-mono text-2xl font-bold tracking-tight tabular-nums">
              1 USDT = {formattedRate} RUB
            </p>
            {updatedTime ? (
              <span className="text-xs text-muted-foreground">
                {t("rate.updatedAt", { time: updatedTime })}
              </span>
            ) : null}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">{t("rate.unavailable")}</p>
        )}
      </CardContent>
    </Card>
  );
}
