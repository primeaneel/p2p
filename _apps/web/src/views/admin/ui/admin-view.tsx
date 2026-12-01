"use client";

import {
  getGetMaintenanceStatusV1AdminMaintenanceGetQueryKey,
  useGetDisputesQueueV1AdminDisputesGet,
  useGetMaintenanceStatusV1AdminMaintenanceGet,
  useReadAuditLogsV1AdminAuditLogsGet,
  useReadPlatformPnlV1AdminReportsPnlGet,
  useToggleMaintenanceStatusV1AdminMaintenancePost,
} from "@generated/endpoints/admin/admin";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Skeleton,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@p2p/ui";
import { useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { AdminDisputeSplitScreen } from "@/features/admin-dispute-center";
import { AdminEnergyCard } from "@/features/admin-energy";
import { AdminProvisioningCard } from "@/features/admin-provisioning";
import { AdminSettingsCard } from "@/features/admin-settings";
import { AdminTradersCard } from "@/features/admin-traders";
import { AdminWithdrawalsCard } from "@/features/admin-withdrawals";
import { useDebouncedValue, useThrottledCallback } from "@/shared/lib/timing";
import { paginateItems, PaginationControls } from "@/shared/ui/pagination-controls";

export function AdminView() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [selectedOrderId, setSelectedOrderId] = React.useState<string | null>(null);
  const [disputesPage, setDisputesPage] = React.useState(1);
  const [auditSearch, setAuditSearch] = React.useState("");
  const [auditPage, setAuditPage] = React.useState(1);
  const debouncedAuditSearch = useDebouncedValue(auditSearch, 300);

  const maintenanceQuery = useGetMaintenanceStatusV1AdminMaintenanceGet();
  const disputesQuery = useGetDisputesQueueV1AdminDisputesGet();
  const pnlQuery = useReadPlatformPnlV1AdminReportsPnlGet();
  const auditLogsQuery = useReadAuditLogsV1AdminAuditLogsGet();

  const toggleMaintenanceMutation = useToggleMaintenanceStatusV1AdminMaintenancePost({
    mutation: {
      onMutate: async ({ data }) => {
        const queryKey = getGetMaintenanceStatusV1AdminMaintenanceGetQueryKey();
        await queryClient.cancelQueries({ queryKey });
        const previous = queryClient.getQueryData<{ maintenance_mode: boolean }>(queryKey);
        if (previous) {
          queryClient.setQueryData(queryKey, { ...previous, maintenance_mode: data.enabled });
        }
        return { previous };
      },
      onError: (_err, _vars, context) => {
        if (context?.previous) {
          queryClient.setQueryData(
            getGetMaintenanceStatusV1AdminMaintenanceGetQueryKey(),
            context.previous,
          );
        }
      },
      onSettled: () => {
        void queryClient.invalidateQueries({
          queryKey: getGetMaintenanceStatusV1AdminMaintenanceGetQueryKey(),
        });
      },
    },
  });

  const throttledDisputesRefresh = useThrottledCallback(() => {
    void disputesQuery.refetch();
  }, 1000);

  const throttledAuditRefresh = useThrottledCallback(() => {
    void auditLogsQuery.refetch();
  }, 1000);

  const disputesList = disputesQuery.data ?? [];
  const {
    pageItems: pagedDisputes,
    totalPages: totalDisputePages,
    safePage: safeDisputePage,
  } = paginateItems(disputesList, disputesPage, 5);

  const filteredAuditLogs = React.useMemo(() => {
    const list = auditLogsQuery.data ?? [];
    const q = debouncedAuditSearch.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (log) =>
        log.action.toLowerCase().includes(q) ||
        log.actor_type.toLowerCase().includes(q) ||
        (log.order_id ?? "").toLowerCase().includes(q),
    );
  }, [auditLogsQuery.data, debouncedAuditSearch]);

  const {
    pageItems: pagedAuditLogs,
    totalPages: totalAuditPages,
    safePage: safeAuditPage,
  } = paginateItems(filteredAuditLogs, auditPage, 8);

  const isMaintenance = Boolean(maintenanceQuery.data?.maintenance_mode);

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold text-white">{t("admin.title")}</h1>
        <p className="text-sm text-slate-300">{t("admin.subtitle")}</p>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <div className="flex items-center gap-3">
            <CardTitle>{t("admin.maintenance")}</CardTitle>
            <Badge variant={isMaintenance ? "destructive" : "success"}>
              {isMaintenance ? "ON" : "OFF"}
            </Badge>
          </div>
          <Switch
            checked={isMaintenance}
            disabled={toggleMaintenanceMutation.isPending}
            onCheckedChange={(checked) =>
              toggleMaintenanceMutation.mutate({ data: { enabled: checked } })
            }
            aria-label={t("admin.maintenance")}
          />
        </CardHeader>
      </Card>

      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t("admin.pnl")}</CardTitle>
          </CardHeader>
          <CardContent>
            {pnlQuery.isLoading ? (
              <Skeleton className="h-24 w-full" />
            ) : pnlQuery.data ? (
              <pre className="overflow-x-auto text-xs text-slate-200">
                {JSON.stringify(pnlQuery.data, null, 2)}
              </pre>
            ) : (
              <p className="text-sm text-slate-400">{t("common.noData")}</p>
            )}
          </CardContent>
        </Card>

        <AdminSettingsCard />
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle>{t("admin.disputes")}</CardTitle>
          <Button variant="ghost" size="sm" onClick={throttledDisputesRefresh}>
            {t("common.refresh")}
          </Button>
        </CardHeader>
        <CardContent>
          {disputesQuery.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-14 w-full" />
              <Skeleton className="h-14 w-full" />
            </div>
          ) : pagedDisputes.length > 0 ? (
            <div className="space-y-2">
              {pagedDisputes.map((d) => (
                <div
                  key={d.dispute_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/10 bg-white/5 p-3 text-sm"
                >
                  <div className="space-y-0.5">
                    <span className="font-mono text-xs text-slate-300">{d.order_id}</span>
                    <p className="text-xs text-slate-400">{d.reason}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge variant="warning">{d.verdict ?? "OPEN"}</Badge>
                    <Button
                      size="sm"
                      variant="glass"
                      onClick={() => setSelectedOrderId(d.order_id)}
                    >
                      {t("admin.openDispute")}
                    </Button>
                  </div>
                </div>
              ))}
              <PaginationControls
                page={safeDisputePage}
                totalPages={totalDisputePages}
                totalItems={disputesList.length}
                onPageChange={setDisputesPage}
              />
            </div>
          ) : (
            <p className="text-sm text-slate-400">{t("common.noData")}</p>
          )}
        </CardContent>
      </Card>

      {selectedOrderId && (
        <AdminDisputeSplitScreen
          orderId={selectedOrderId}
          onClose={() => setSelectedOrderId(null)}
          onResolved={() => void disputesQuery.refetch()}
        />
      )}

      <AdminTradersCard />

      <AdminWithdrawalsCard />

      <AdminEnergyCard />

      <AdminProvisioningCard />

      <Card>
        <CardHeader className="flex flex-wrap flex-row items-center justify-between gap-2">
          <CardTitle>{t("admin.auditLogs")}</CardTitle>
          <div className="flex items-center gap-2">
            <Input
              value={auditSearch}
              onChange={(e) => {
                setAuditSearch(e.target.value);
                setAuditPage(1);
              }}
              placeholder={t("common.searchPlaceholder")}
              className="h-8 w-44 text-xs"
            />
            <Button variant="ghost" size="sm" onClick={throttledAuditRefresh}>
              {t("common.refresh")}
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          {auditLogsQuery.isLoading ? (
            <div className="space-y-2">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : pagedAuditLogs.length > 0 ? (
            <div className="space-y-3">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{t("admin.auditAction")}</TableHead>
                    <TableHead>{t("admin.auditActor")}</TableHead>
                    <TableHead>{t("common.orderId")}</TableHead>
                    <TableHead>{t("common.createdAt")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {pagedAuditLogs.map((log) => (
                    <TableRow key={log.audit_id}>
                      <TableCell className="font-mono text-xs">{log.action}</TableCell>
                      <TableCell className="text-xs">{log.actor_type}</TableCell>
                      <TableCell className="font-mono text-xs">{log.order_id ?? "—"}</TableCell>
                      <TableCell className="text-xs text-slate-400">
                        {new Date(log.created_at).toLocaleString()}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <PaginationControls
                page={safeAuditPage}
                totalPages={totalAuditPages}
                totalItems={filteredAuditLogs.length}
                onPageChange={setAuditPage}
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
