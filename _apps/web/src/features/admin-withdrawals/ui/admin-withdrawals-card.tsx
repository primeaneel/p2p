"use client";

import {
  useAdminAutoPayoutWithdrawalV1AdminWithdrawalsWithdrawalIdAutoPayoutPost,
  useAdminConfirmWithdrawalV1AdminWithdrawalsWithdrawalIdConfirmPost,
  useAdminFailWithdrawalV1AdminWithdrawalsWithdrawalIdFailPost,
  useAdminListWithdrawalsV1AdminWithdrawalsGet,
} from "@generated/endpoints/admin/admin";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@p2p/ui";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { paginateItems, PaginationControls } from "@/shared/ui/pagination-controls";

export function AdminWithdrawalsCard() {
  const { t } = useTranslation();
  const [txHashById, setTxHashById] = React.useState<Record<string, string>>({});
  const [page, setPage] = React.useState(1);

  const withdrawalsQuery = useAdminListWithdrawalsV1AdminWithdrawalsGet();

  const autoPayoutMutation =
    useAdminAutoPayoutWithdrawalV1AdminWithdrawalsWithdrawalIdAutoPayoutPost({
      mutation: {
        onSuccess: () => {
          void withdrawalsQuery.refetch();
        },
      },
    });

  const confirmMutation = useAdminConfirmWithdrawalV1AdminWithdrawalsWithdrawalIdConfirmPost({
    mutation: {
      onSuccess: () => {
        void withdrawalsQuery.refetch();
      },
    },
  });

  const failMutation = useAdminFailWithdrawalV1AdminWithdrawalsWithdrawalIdFailPost({
    mutation: {
      onSuccess: () => {
        void withdrawalsQuery.refetch();
      },
    },
  });

  const isAnyPending =
    autoPayoutMutation.isPending || confirmMutation.isPending || failMutation.isPending;

  const list = withdrawalsQuery.data ?? [];
  const { pageItems: pagedWithdrawals, totalPages, safePage } = paginateItems(list, page, 6);

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>{t("admin.withdrawalsTitle")}</CardTitle>
        <Button variant="ghost" size="sm" onClick={() => void withdrawalsQuery.refetch()}>
          {t("common.refresh")}
        </Button>
      </CardHeader>
      <CardContent className="space-y-4">
        {(autoPayoutMutation.isError || confirmMutation.isError || failMutation.isError) && (
          <Alert variant="destructive">{t("common.error")}</Alert>
        )}

        {withdrawalsQuery.isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : pagedWithdrawals.length > 0 ? (
          <div className="space-y-3">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t("admin.auditActor")}</TableHead>
                  <TableHead>{t("wallet.toAddress")}</TableHead>
                  <TableHead>{t("common.amountUsdt")}</TableHead>
                  <TableHead>{t("common.status")}</TableHead>
                  <TableHead className="text-right">{t("admin.action")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {pagedWithdrawals.map((w) => {
                  const isPendingStatus = w.status.toLowerCase() === "pending";
                  const txHash = txHashById[w.withdrawal_id] ?? "";
                  return (
                    <TableRow key={w.withdrawal_id}>
                      <TableCell className="text-xs">{w.owner_type}</TableCell>
                      <TableCell className="font-mono text-xs">{w.target_address}</TableCell>
                      <TableCell>{w.amount_usdt} USDT</TableCell>
                      <TableCell>
                        <Badge>{w.status}</Badge>
                      </TableCell>
                      <TableCell className="text-right">
                        {isPendingStatus ? (
                          <div className="flex flex-wrap items-center justify-end gap-2">
                            <Button
                              size="sm"
                              variant="glass"
                              disabled={isAnyPending}
                              onClick={() =>
                                autoPayoutMutation.mutate({ withdrawalId: w.withdrawal_id })
                              }
                            >
                              {t("admin.autoPayout")}
                            </Button>
                            <Input
                              value={txHash}
                              onChange={(e) =>
                                setTxHashById((prev) => ({
                                  ...prev,
                                  [w.withdrawal_id]: e.target.value,
                                }))
                              }
                              placeholder="tx_hash"
                              className="h-8 w-28 text-xs"
                            />
                            <Button
                              size="sm"
                              disabled={isAnyPending || txHash.trim().length < 4}
                              onClick={() =>
                                confirmMutation.mutate({
                                  withdrawalId: w.withdrawal_id,
                                  data: { tx_hash: txHash.trim() },
                                })
                              }
                            >
                              {t("admin.confirm")}
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={isAnyPending}
                              onClick={() =>
                                failMutation.mutate({
                                  withdrawalId: w.withdrawal_id,
                                  data: { reason: "Rejected by admin", canceled: true },
                                })
                              }
                            >
                              {t("admin.reject")}
                            </Button>
                          </div>
                        ) : (
                          <span className="font-mono text-xs text-slate-400">
                            {w.tx_hash ?? "—"}
                          </span>
                        )}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
            <PaginationControls
              page={safePage}
              totalPages={totalPages}
              totalItems={list.length}
              onPageChange={setPage}
            />
          </div>
        ) : (
          <p className="text-sm text-slate-400">{t("common.noData")}</p>
        )}
      </CardContent>
    </Card>
  );
}
