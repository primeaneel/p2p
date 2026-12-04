"use client";

import {
  getGetDisputesQueueV1AdminDisputesGetQueryKey,
  getGetMaintenanceStatusV1AdminMaintenanceGetQueryKey,
  useGetDisputesQueueV1AdminDisputesGet,
  useGetMaintenanceStatusV1AdminMaintenanceGet,
  useResolveOrderDisputeV1AdminDisputesOrderIdResolvePost,
  useToggleMaintenanceStatusV1AdminMaintenancePost,
} from "@generated/endpoints/admin/admin";
import { DisputeVerdict } from "@generated/model";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Separator,
  Skeleton,
  Switch,
  toast,
} from "@p2p/ui";
import { useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { getApiErrorMessage } from "@/shared/lib/error";

/** Minimal Admin MVP view: maintenance mode toggle and dispute resolution queue. */
export function AdminView() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();

  const maintenanceQuery = useGetMaintenanceStatusV1AdminMaintenanceGet();
  const toggleMaintenanceMutation = useToggleMaintenanceStatusV1AdminMaintenancePost();
  const disputesQuery = useGetDisputesQueueV1AdminDisputesGet({ unresolved_only: true });
  const resolveMutation = useResolveOrderDisputeV1AdminDisputesOrderIdResolvePost();

  const handleToggleMaintenance = async (enabled: boolean) => {
    try {
      await toggleMaintenanceMutation.mutateAsync({ data: { enabled } });
      await queryClient.invalidateQueries({
        queryKey: getGetMaintenanceStatusV1AdminMaintenanceGetQueryKey(),
      });
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleResolve = async (orderId: string, verdict: DisputeVerdict) => {
    try {
      await resolveMutation.mutateAsync({ orderId, data: { verdict } });
      await queryClient.invalidateQueries({
        queryKey: getGetDisputesQueueV1AdminDisputesGetQueryKey({ unresolved_only: true }),
      });
      toast.success(t("common.success"));
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-4">
          <div>
            <CardTitle>{t("admin.title")}</CardTitle>
            <CardDescription>{t("admin.maintenance")}</CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant={maintenanceQuery.data?.maintenance_mode ? "destructive" : "outline"}>
              {maintenanceQuery.data?.maintenance_mode ? "ON" : "OFF"}
            </Badge>
            <Switch
              checked={Boolean(maintenanceQuery.data?.maintenance_mode)}
              disabled={toggleMaintenanceMutation.isPending || maintenanceQuery.isLoading}
              onCheckedChange={(checked) => void handleToggleMaintenance(checked)}
            />
          </div>
        </CardHeader>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">{t("admin.disputes")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {disputesQuery.isLoading ? (
            <Skeleton className="h-14 w-full" />
          ) : !disputesQuery.data?.length ? (
            <p className="text-sm text-muted-foreground">{t("common.noData")}</p>
          ) : (
            disputesQuery.data.map((dispute, idx) => (
              <React.Fragment key={dispute.dispute_id}>
                {idx > 0 ? <Separator /> : null}
                <div className="flex flex-wrap items-center justify-between gap-2 py-1">
                  <div>
                    <p className="font-mono text-xs">{dispute.order_id}</p>
                    <p className="text-xs text-muted-foreground">{dispute.reason}</p>
                  </div>
                  <div className="flex gap-2">
                    <Button
                      type="button"
                      size="xs"
                      onClick={() =>
                        void handleResolve(dispute.order_id, DisputeVerdict.Resolved_Paid)
                      }
                      disabled={resolveMutation.isPending}
                    >
                      Paid
                    </Button>
                    <Button
                      type="button"
                      size="xs"
                      variant="destructive"
                      onClick={() =>
                        void handleResolve(dispute.order_id, DisputeVerdict.Resolved_Failed)
                      }
                      disabled={resolveMutation.isPending}
                    >
                      Failed
                    </Button>
                  </div>
                </div>
              </React.Fragment>
            ))
          )}
        </CardContent>
      </Card>
    </div>
  );
}
