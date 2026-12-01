"use client";

import {
  useAdminBanTraderV1AdminTradersTraderIdBanPost,
  useAdminListTradersV1AdminTradersGet,
  useAdminUnbanTraderV1AdminTradersTraderIdUnbanPost,
} from "@generated/endpoints/admin/admin";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@p2p/ui";
import { useTranslation } from "react-i18next";

export function AdminTradersCard() {
  const { t } = useTranslation();
  const tradersQuery = useAdminListTradersV1AdminTradersGet();

  const banMutation = useAdminBanTraderV1AdminTradersTraderIdBanPost({
    mutation: {
      onSuccess: () => {
        void tradersQuery.refetch();
      },
    },
  });

  const unbanMutation = useAdminUnbanTraderV1AdminTradersTraderIdUnbanPost({
    mutation: {
      onSuccess: () => {
        void tradersQuery.refetch();
      },
    },
  });

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>{t("admin.tradersTitle")}</CardTitle>
        <Button variant="ghost" size="sm" onClick={() => void tradersQuery.refetch()}>
          {t("common.refresh")}
        </Button>
      </CardHeader>
      <CardContent>
        {tradersQuery.isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : tradersQuery.data && tradersQuery.data.length > 0 ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t("admin.traderName")}</TableHead>
                <TableHead>{t("admin.spreadRate")}</TableHead>
                <TableHead>{t("common.status")}</TableHead>
                <TableHead className="text-right">{t("admin.action")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {tradersQuery.data.map((trader) => (
                <TableRow key={trader.id}>
                  <TableCell className="font-medium">{trader.name}</TableCell>
                  <TableCell className="font-mono text-xs">{trader.spread_rate}</TableCell>
                  <TableCell className="space-x-1.5">
                    <Badge variant={trader.is_online ? "success" : "secondary"}>
                      {trader.is_online ? t("trader.online") : t("trader.offline")}
                    </Badge>
                    {trader.is_banned && <Badge variant="destructive">{t("admin.banned")}</Badge>}
                  </TableCell>
                  <TableCell className="text-right">
                    {trader.is_banned ? (
                      <Button
                        size="sm"
                        variant="glass"
                        disabled={unbanMutation.isPending}
                        onClick={() => unbanMutation.mutate({ traderId: trader.id })}
                      >
                        {t("admin.unban")}
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={banMutation.isPending}
                        onClick={() => banMutation.mutate({ traderId: trader.id })}
                      >
                        {t("admin.ban")}
                      </Button>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <p className="text-sm text-slate-400">{t("common.noData")}</p>
        )}
      </CardContent>
    </Card>
  );
}
