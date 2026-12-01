"use client";

import { Button } from "@p2p/ui";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useTranslation } from "react-i18next";

export function paginateItems<T>(
  items: readonly T[],
  page: number,
  pageSize: number,
): { pageItems: T[]; totalPages: number; safePage: number } {
  const totalPages = Math.max(1, Math.ceil(items.length / pageSize));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const start = (safePage - 1) * pageSize;
  return {
    pageItems: items.slice(start, start + pageSize),
    totalPages,
    safePage,
  };
}

export interface PaginationControlsProps {
  page: number;
  totalPages: number;
  totalItems: number;
  onPageChange: (nextPage: number) => void;
}

export function PaginationControls({
  page,
  totalPages,
  totalItems,
  onPageChange,
}: PaginationControlsProps) {
  const { t } = useTranslation();

  if (totalPages <= 1) return null;

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 pt-3 text-xs text-slate-300">
      <span>
        {t("common.pageOf", { page, totalPages })} ({totalItems})
      </span>
      <div className="flex items-center gap-1.5">
        <Button
          type="button"
          size="sm"
          variant="glass"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
          aria-label={t("common.prevPage")}
        >
          <ChevronLeft className="size-3.5" />
        </Button>
        <Button
          type="button"
          size="sm"
          variant="glass"
          disabled={page >= totalPages}
          onClick={() => onPageChange(page + 1)}
          aria-label={t("common.nextPage")}
        >
          <ChevronRight className="size-3.5" />
        </Button>
      </div>
    </div>
  );
}
