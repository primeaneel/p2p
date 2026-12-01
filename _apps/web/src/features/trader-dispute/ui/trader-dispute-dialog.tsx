"use client";

import {
  useCreateTraderDisputeV1TraderOrdersOrderIdDisputePost,
  useGetTraderDisputeMessagesV1TraderOrdersOrderIdDisputeMessagesGet,
  usePostTraderDisputeMessageV1TraderOrdersOrderIdDisputeMessagesPost,
} from "@generated/endpoints/trader/trader";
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
  Input,
  Label,
  Skeleton,
  Textarea,
} from "@p2p/ui";
import { MessageSquareWarning, Paperclip, Send } from "lucide-react";
import * as React from "react";
import { useTranslation } from "react-i18next";

export interface TraderDisputeDialogProps {
  orderId: string;
  status: string;
  onOrderUpdated?: () => void;
}

export function TraderDisputeDialog({ orderId, status, onOrderUpdated }: TraderDisputeDialogProps) {
  const { t } = useTranslation();
  const [open, setOpen] = React.useState(false);
  const [reason, setReason] = React.useState("");
  const [comment, setComment] = React.useState("");
  const [evidenceFile, setEvidenceFile] = React.useState<File | null>(null);
  const [messageText, setMessageText] = React.useState("");
  const [attachment, setAttachment] = React.useState<File | null>(null);

  const isDisputed = status.toLowerCase() === "dispute" || status.toLowerCase() === "disputed";

  const messagesQuery = useGetTraderDisputeMessagesV1TraderOrdersOrderIdDisputeMessagesGet(
    orderId,
    {
      query: {
        enabled: open && isDisputed,
        refetchInterval: open && isDisputed ? 5000 : false,
      },
    },
  );

  const openDisputeMutation = useCreateTraderDisputeV1TraderOrdersOrderIdDisputePost({
    mutation: {
      onSuccess: () => {
        setReason("");
        setComment("");
        setEvidenceFile(null);
        onOrderUpdated?.();
        void messagesQuery.refetch();
      },
    },
  });

  const sendMessageMutation = usePostTraderDisputeMessageV1TraderOrdersOrderIdDisputeMessagesPost({
    mutation: {
      onSuccess: () => {
        setMessageText("");
        setAttachment(null);
        void messagesQuery.refetch();
      },
    },
  });

  const handleOpenDispute = (e: React.FormEvent) => {
    e.preventDefault();
    if (!reason.trim() || !evidenceFile) return;
    openDisputeMutation.mutate({
      orderId,
      data: {
        reason: reason.trim(),
        file: evidenceFile,
        comment: comment.trim() || null,
      },
    });
  };

  const handleSendMessage = (e: React.FormEvent) => {
    e.preventDefault();
    if (!messageText.trim()) return;
    sendMessageMutation.mutate({
      orderId,
      data: {
        message: messageText.trim(),
        file: attachment,
      },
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
            <div className="space-y-1">
              <Label htmlFor={`trader-dispute-reason-${orderId}`}>{t("user.disputeReason")}</Label>
              <Input
                id={`trader-dispute-reason-${orderId}`}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder={t("user.disputeReasonPlaceholder")}
                minLength={3}
                maxLength={500}
                required
              />
            </div>

            <div className="space-y-1">
              <Label htmlFor={`trader-dispute-file-${orderId}`}>{t("trader.evidenceFile")}</Label>
              <input
                id={`trader-dispute-file-${orderId}`}
                type="file"
                accept="application/pdf,image/*"
                onChange={(e) => setEvidenceFile(e.target.files?.[0] ?? null)}
                className="block w-full cursor-pointer rounded-xl border border-white/15 bg-white/5 px-3 py-2 text-xs text-slate-200 file:mr-3 file:rounded-lg file:border-0 file:bg-sky-500/20 file:px-3 file:py-1 file:text-xs file:font-medium file:text-sky-200"
                required
              />
            </div>

            <div className="space-y-1">
              <Label htmlFor={`trader-dispute-comment-${orderId}`}>
                {t("trader.commentOptional")}
              </Label>
              <Textarea
                id={`trader-dispute-comment-${orderId}`}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                rows={2}
              />
            </div>

            {openDisputeMutation.isError && (
              <Alert variant="destructive">{t("common.error")}</Alert>
            )}

            <Button
              type="submit"
              className="w-full"
              disabled={!evidenceFile || openDisputeMutation.isPending}
            >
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
              <input
                type="file"
                accept="application/pdf,image/*"
                onChange={(e) => setAttachment(e.target.files?.[0] ?? null)}
                className="block w-full cursor-pointer text-xs text-slate-300"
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
