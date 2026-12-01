"use client";

import {
  useDisputeOrderEndpointV1UserOrdersOrderIdDisputePost,
  useGetUserDisputeMessagesV1UserOrdersOrderIdDisputeMessagesGet,
  usePostUserDisputeMessageV1UserOrdersOrderIdDisputeMessagesPost,
} from "@generated/endpoints/user/user";
import {
  Alert,
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  Label,
  Skeleton,
  Textarea,
} from "@p2p/ui";
import { MessageSquareWarning, Paperclip, Send } from "lucide-react";
import * as React from "react";
import { useTranslation } from "react-i18next";

export interface OrderDisputeDialogProps {
  orderId: string;
  status: string;
  onOrderUpdated?: () => void;
}

export function OrderDisputeDialog({ orderId, status, onOrderUpdated }: OrderDisputeDialogProps) {
  const { t } = useTranslation();
  const [open, setOpen] = React.useState(false);
  const [reason, setReason] = React.useState("");
  const [messageText, setMessageText] = React.useState("");

  const isDisputed = status.toLowerCase() === "dispute" || status.toLowerCase() === "disputed";

  const messagesQuery = useGetUserDisputeMessagesV1UserOrdersOrderIdDisputeMessagesGet(orderId, {
    query: {
      enabled: open && isDisputed,
      refetchInterval: open && isDisputed ? 5000 : false,
    },
  });

  const openDisputeMutation = useDisputeOrderEndpointV1UserOrdersOrderIdDisputePost({
    mutation: {
      onSuccess: () => {
        setReason("");
        onOrderUpdated?.();
        void messagesQuery.refetch();
      },
    },
  });

  const sendMessageMutation = usePostUserDisputeMessageV1UserOrdersOrderIdDisputeMessagesPost({
    mutation: {
      onSuccess: () => {
        setMessageText("");
        void messagesQuery.refetch();
      },
    },
  });

  const handleOpenDispute = (e: React.FormEvent) => {
    e.preventDefault();
    if (!reason.trim()) return;
    openDisputeMutation.mutate({
      orderId,
      data: { reason: reason.trim() },
    });
  };

  const handleSendMessage = (e: React.FormEvent) => {
    e.preventDefault();
    if (!messageText.trim()) return;
    sendMessageMutation.mutate({
      orderId,
      data: { message: messageText.trim() },
    });
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" variant={isDisputed ? "default" : "glass"}>
          <MessageSquareWarning className="mr-1.5 h-3.5 w-3.5" />
          {isDisputed ? t("user.disputeChat") : t("user.disputeOrder")}
        </Button>
      </DialogTrigger>

      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{isDisputed ? t("user.disputeChat") : t("user.disputeOrder")}</DialogTitle>
          <DialogDescription className="font-mono text-xs">{orderId}</DialogDescription>
        </DialogHeader>

        {!isDisputed ? (
          <form onSubmit={handleOpenDispute} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor={`dispute-reason-${orderId}`}>{t("user.disputeReason")}</Label>
              <Textarea
                id={`dispute-reason-${orderId}`}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder={t("user.disputeReasonPlaceholder")}
                maxLength={512}
                required
              />
            </div>

            {openDisputeMutation.isError && (
              <Alert variant="destructive">{t("common.error")}</Alert>
            )}

            <Button type="submit" className="w-full" disabled={openDisputeMutation.isPending}>
              {openDisputeMutation.isPending ? t("common.loading") : t("user.disputeOrder")}
            </Button>
          </form>
        ) : (
          <div className="space-y-4">
            <div className="max-h-72 space-y-2 overflow-y-auto rounded-xl border border-white/10 bg-slate-950/40 p-3">
              {messagesQuery.isLoading ? (
                <div className="space-y-2">
                  <Skeleton className="h-12 w-full" />
                  <Skeleton className="h-12 w-full" />
                </div>
              ) : messagesQuery.data && messagesQuery.data.length > 0 ? (
                messagesQuery.data.map((msg) => (
                  <div
                    key={msg.message_id}
                    className="space-y-1 rounded-lg border border-white/10 bg-white/5 p-2.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <Badge variant="outline" className="text-[10px] uppercase">
                        {msg.sender_type}
                      </Badge>
                      <span className="text-[10px] text-slate-400">
                        {new Date(msg.created_at).toLocaleTimeString()}
                      </span>
                    </div>
                    <p className="text-sm text-slate-100 whitespace-pre-wrap">{msg.message}</p>
                    {msg.attachment_storage_key && (
                      <div className="flex items-center gap-1 text-xs text-sky-300">
                        <Paperclip className="h-3 w-3" />
                        <span className="truncate font-mono">{msg.attachment_storage_key}</span>
                      </div>
                    )}
                  </div>
                ))
              ) : (
                <p className="text-center text-xs text-slate-400">{t("user.disputeNoMessages")}</p>
              )}
            </div>

            <form onSubmit={handleSendMessage} className="space-y-2">
              <Textarea
                value={messageText}
                onChange={(e) => setMessageText(e.target.value)}
                placeholder={t("user.disputeMessagePlaceholder")}
                maxLength={2000}
                rows={2}
                required
              />
              {sendMessageMutation.isError && (
                <Alert variant="destructive">{t("common.error")}</Alert>
              )}
              <Button type="submit" className="w-full" disabled={sendMessageMutation.isPending}>
                <Send className="mr-1.5 h-3.5 w-3.5" />
                {sendMessageMutation.isPending ? t("common.loading") : t("user.sendMessage")}
              </Button>
            </form>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
