"use client";

import {
  useGetDisputesQueueV1AdminDisputesGet,
  useGetMaintenanceStatusV1AdminMaintenanceGet,
  useGetSettingsEndpointV1AdminSettingsGet,
  useReadPlatformPnlV1AdminReportsPnlGet,
  useToggleMaintenanceStatusV1AdminMaintenancePost,
} from "@generated/endpoints/admin/admin";
import { Badge, Card, CardContent, CardHeader, CardTitle, Switch } from "@p2p/ui";
import { useTranslation } from "react-i18next";

export function AdminView() {
  const { t } = useTranslation();

  const maintenanceQuery = useGetMaintenanceStatusV1AdminMaintenanceGet();
  const settingsQuery = useGetSettingsEndpointV1AdminSettingsGet();
  const disputesQuery = useGetDisputesQueueV1AdminDisputesGet();
  const pnlQuery = useReadPlatformPnlV1AdminReportsPnlGet();

  const toggleMaintenanceMutation = useToggleMaintenanceStatusV1AdminMaintenancePost({
    mutation: {
      onSuccess: () => {
        void maintenanceQuery.refetch();
      },
    },
  });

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
            {pnlQuery.data ? (
              <pre className="overflow-x-auto text-xs text-slate-200">
                {JSON.stringify(pnlQuery.data, null, 2)}
              </pre>
            ) : (
              <p className="text-sm text-slate-400">{t("common.noData")}</p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>{t("admin.settings")}</CardTitle>
          </CardHeader>
          <CardContent>
            {settingsQuery.data ? (
              <pre className="overflow-x-auto text-xs text-slate-200">
                {JSON.stringify(settingsQuery.data, null, 2)}
              </pre>
            ) : (
              <p className="text-sm text-slate-400">{t("common.noData")}</p>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{t("admin.disputes")}</CardTitle>
        </CardHeader>
        <CardContent>
          {disputesQuery.data && disputesQuery.data.length > 0 ? (
            <div className="space-y-2">
              {disputesQuery.data.map((d) => (
                <div
                  key={d.dispute_id}
                  className="flex items-center justify-between rounded-xl border border-white/10 bg-white/5 p-3 text-sm"
                >
                  <span className="font-mono text-xs text-slate-300">{d.order_id}</span>
                  <Badge variant="warning">{d.verdict ?? d.reason}</Badge>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-sm text-slate-400">{t("common.noData")}</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
