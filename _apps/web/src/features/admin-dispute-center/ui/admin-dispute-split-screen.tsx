"use client";

import {
  useAdminRedeliverOrderWebhookV1AdminOrdersOrderIdWebhooksRedeliverPost,
  usePostAdminDisputeMessageV1AdminDisputesOrderIdMessagesPost,
  useReadDisputeSplitScreenV1AdminDisputesOrderIdGet,
  useResolveOrderDisputeV1AdminDisputesOrderIdResolvePost,
} from "@generated/endpoints/admin/admin";
import { DisputeVerdict } from "@generated/model";
import {
  Alert,
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Textarea,
} from "@p2p/ui";
import { FileDown, Gavel, RefreshCw, Send, X } from "lucide-react";
import * as React from "react";
import { useTranslation } from "react-i18next";

export interface AdminDisputeSplitScreenProps {
  orderId: string;
  onClose: () => void;
  onResolved?: () => void;
}

export function AdminDisputeSplitScreen({
  orderId,
  onClose,
  onResolved,
}: AdminDisputeSplitScreenProps) {
  const { t } = useTranslation();
  const [messageText, setMessageText] = React.useState("");
  const [verdict, setVerdict] = React.useState<DisputeVerdict>(DisputeVerdict.Resolved_Paid);
  const [actualRate, setActualRate] = React.useState("");
  const [penaltyUsdt, setPenaltyUsdt] = React.useState("0");

  const detailQuery = useReadDisputeSplitScreenV1AdminDisputesOrderIdGet(orderId, {
    query: {
      refetchInterval: 5000,
    },
  });

  const sendMessageMutation = usePostAdminDisputeMessageV1AdminDisputesOrderIdMessagesPost({
    mutation: {
      onSuccess: () => {
        setMessageText("");
        void detailQuery.refetch();
      },
    },
  });

  const resolveMutation = useResolveOrderDisputeV1AdminDisputesOrderIdResolvePost({
    mutation: {
      onSuccess: () => {
        void detailQuery.refetch();
        onResolved?.();
      },
    },
  });

  const redeliverMutation =
    useAdminRedeliverOrderWebhookV1AdminOrdersOrderIdWebhooksRedeliverPost();

  const handleSendMessage = (e: React.FormEvent) => {
    e.preventDefault();
    if (!messageText.trim()) return;
    sendMessageMutation.mutate({
      orderId,
      data: { message: messageText.trim() },
    });
  };

  const handleResolve = (e: React.FormEvent) => {
    e.preventDefault();
    resolveMutation.mutate({
      orderId,
      data: {
        verdict,
        actual_rate: actualRate.trim() || null,
        penalty_usdt: penaltyUsdt.trim() || "0",
      },
    });
  };

  return (
    <Card className="border-sky-400/30">
      <CardHeader className="flex flex-row items-center justify-between gap-4">
        <div>
          <CardTitle>{t("admin.arbitrationCenter")}</CardTitle>
          <CardDescription className="font-mono text-xs">{orderId}</CardDescription>
        </div>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="glass"
            size="sm"
            disabled={redeliverMutation.isPending}
            onClick={() => redeliverMutation.mutate({ orderId })}
          >
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
            {t("admin.redeliverWebhook")}
          </Button>
          <Button type="button" variant="ghost" size="sm" onClick={onClose}>
            <X className="mr-1 h-4 w-4" />
            {t("common.cancel")}
          </Button>
        </div>
      </CardHeader>

      <CardContent>
        {detailQuery.isLoading ? (
          <div className="grid gap-6 lg:grid-cols-2">
            <Skeleton className="h-64 w-full" />
            <Skeleton className="h-64 w-full" />
          </div>
        ) : detailQuery.data ? (
          <div className="grid gap-6 lg:grid-cols-2">
            {/* Left Pane: Order, QR, Receipts, Timeline */}
            <div className="space-y-4">
              <div className="space-y-2 rounded-xl border border-white/10 bg-white/5 p-4 text-sm">
                <div className="flex items-center justify-between">
                  <span className="text-slate-400">{t("common.status")}</span>
                  <Badge>{detailQuery.data.order_status}</Badge>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-400">{t("common.amountRub")}</span>
                  <span className="font-mono text-white">{detailQuery.data.amount_rub} RUB</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-400">{t("common.amountUsdt")}</span>
                  <span className="font-mono text-white">{detailQuery.data.amount_usdt} USDT</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-400">{t("common.rate")}</span>
                  <span className="font-mono text-white">{detailQuery.data.rate_locked}</span>
                </div>
                <div className="pt-1">
                  <span className="text-xs text-slate-400">QR Payload</span>
                  <p className="mt-1 break-all rounded-lg bg-slate-950/60 p-2 font-mono text-xs text-sky-300">
                    {detailQuery.data.qr_payload}
                  </p>
                </div>
              </div>

              <div className="space-y-2 rounded-xl border border-white/10 bg-white/5 p-4">
                <h3 className="text-sm font-semibold text-white">{t("admin.receipts")}</h3>
                {detailQuery.data.receipts.length > 0 ? (
                  <div className="space-y-2">
                    {detailQuery.data.receipts.map((receipt) => (
                      <div
                        key={receipt.receipt_id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/10 bg-slate-950/40 p-2.5 text-xs"
                      >
                        <div className="space-y-0.5">
                          <div className="flex items-center gap-2">
                            <Badge variant="outline">{receipt.verification_status}</Badge>
                            {receipt.parsed_amount_rub && (
                              <span className="font-mono text-emerald-300">
                                {receipt.parsed_amount_rub} RUB
                              </span>
                            )}
                          </div>
                          {receipt.pdf_producer && (
                            <p className="text-slate-400">Producer: {receipt.pdf_producer}</p>
                          )}
                          {receipt.failure_reason && (
                            <p className="text-rose-300">{receipt.failure_reason}</p>
                          )}
                        </div>
                        <Button asChild size="sm" variant="glass">
                          <a href={receipt.receipt_url} target="_blank" rel="noopener noreferrer">
                            <FileDown className="mr-1 h-3.5 w-3.5" />
                            PDF
                          </a>
                        </Button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-slate-400">{t("common.noData")}</p>
                )}
              </div>

              <div className="space-y-2 rounded-xl border border-white/10 bg-white/5 p-4">
                <h3 className="text-sm font-semibold text-white">{t("admin.timeline")}</h3>
                <div className="max-h-40 space-y-1.5 overflow-y-auto text-xs">
                  {detailQuery.data.audit_logs.map((log) => (
                    <div
                      key={log.audit_id}
                      className="flex items-center justify-between gap-2 border-b border-white/5 pb-1"
                    >
                      <span className="font-mono text-slate-200">{log.action}</span>
                      <span className="text-slate-400">
                        {new Date(log.created_at).toLocaleTimeString()}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* Right Pane: Chat & Verdict */}
            <div className="space-y-4">
              <div className="space-y-3 rounded-xl border border-white/10 bg-white/5 p-4">
                <h3 className="text-sm font-semibold text-white">{t("user.disputeChat")}</h3>
                <div className="max-h-56 space-y-2 overflow-y-auto rounded-lg bg-slate-950/40 p-3">
                  {detailQuery.data.messages.length > 0 ? (
                    detailQuery.data.messages.map((msg) => (
                      <div
                        key={msg.message_id}
                        className="space-y-1 rounded-lg border border-white/10 bg-white/5 p-2"
                      >
                        <div className="flex items-center justify-between">
                          <Badge variant="outline" className="text-[10px] uppercase">
                            {msg.sender_type}
                          </Badge>
                          <span className="text-[10px] text-slate-400">
                            {new Date(msg.created_at).toLocaleTimeString()}
                          </span>
                        </div>
                        <p className="text-xs text-slate-100 whitespace-pre-wrap">{msg.message}</p>
                      </div>
                    ))
                  ) : (
                    <p className="text-center text-xs text-slate-400">
                      {t("user.disputeNoMessages")}
                    </p>
                  )}
                </div>

                <form onSubmit={handleSendMessage} className="space-y-2">
                  <Textarea
                    value={messageText}
                    onChange={(e) => setMessageText(e.target.value)}
                    placeholder={t("user.disputeMessagePlaceholder")}
                    rows={2}
                    required
                  />
                  <Button
                    type="submit"
                    size="sm"
                    variant="glass"
                    disabled={sendMessageMutation.isPending}
                  >
                    <Send className="mr-1.5 h-3.5 w-3.5" />
                    {t("user.sendMessage")}
                  </Button>
                </form>
              </div>

              <form
                onSubmit={handleResolve}
                className="space-y-3 rounded-xl border border-white/10 bg-white/5 p-4"
              >
                <h3 className="text-sm font-semibold text-white">{t("admin.verdictTitle")}</h3>
                <div className="space-y-1">
                  <Label>{t("admin.verdictLabel")}</Label>
                  <Select
                    value={verdict}
                    onValueChange={(value) => setVerdict(value as DisputeVerdict)}
                  >
                    <SelectTrigger>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value={DisputeVerdict.Resolved_Paid}>Resolved_Paid</SelectItem>
                      <SelectItem value={DisputeVerdict.Resolved_Failed}>
                        Resolved_Failed
                      </SelectItem>
                      <SelectItem value={DisputeVerdict.Resolved_Penalty}>
                        Resolved_Penalty
                      </SelectItem>
                    </SelectContent>
                  </Select>
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <Label htmlFor="dispute-actual-rate">{t("admin.actualRate")}</Label>
                    <Input
                      id="dispute-actual-rate"
                      value={actualRate}
                      onChange={(e) => setActualRate(e.target.value)}
                      placeholder="Optional"
                    />
                  </div>
                  <div className="space-y-1">
                    <Label htmlFor="dispute-penalty">{t("admin.penaltyUsdt")}</Label>
                    <Input
                      id="dispute-penalty"
                      value={penaltyUsdt}
                      onChange={(e) => setPenaltyUsdt(e.target.value)}
                    />
                  </div>
                </div>

                {resolveMutation.isSuccess && (
                  <Alert variant="success">{t("common.success")}</Alert>
                )}
                {resolveMutation.isError && (
                  <Alert variant="destructive">{t("common.error")}</Alert>
                )}

                <Button type="submit" className="w-full" disabled={resolveMutation.isPending}>
                  <Gavel className="mr-1.5 h-4 w-4" />
                  {resolveMutation.isPending ? t("common.loading") : t("admin.resolveBtn")}
                </Button>
              </form>
            </div>
          </div>
        ) : (
          <Alert variant="destructive">{t("common.error")}</Alert>
        )}
      </CardContent>
    </Card>
  );
}
