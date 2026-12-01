"use client";

import { useUploadOrderReceiptV1TraderOrdersOrderIdReceiptPost } from "@generated/endpoints/trader/trader";
import {
  Alert,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  Label,
} from "@p2p/ui";
import { FileUp } from "lucide-react";
import * as React from "react";
import { useTranslation } from "react-i18next";

export interface TraderReceiptUploadDialogProps {
  orderId: string;
  onUploaded?: () => void;
}

export function TraderReceiptUploadDialog({ orderId, onUploaded }: TraderReceiptUploadDialogProps) {
  const { t } = useTranslation();
  const [open, setOpen] = React.useState(false);
  const [file, setFile] = React.useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = React.useState<string | null>(null);

  const uploadMutation = useUploadOrderReceiptV1TraderOrdersOrderIdReceiptPost({
    mutation: {
      onSuccess: () => {
        onUploaded?.();
        setOpen(false);
      },
    },
  });

  React.useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl);
      }
    };
  }, [previewUrl]);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files?.[0] ?? null;
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
    }
    setFile(selected);
    setPreviewUrl(selected ? URL.createObjectURL(selected) : null);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) return;
    uploadMutation.mutate({
      orderId,
      data: { file },
    });
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" variant="default">
          <FileUp className="mr-1.5 h-3.5 w-3.5" />
          {t("trader.uploadReceipt")}
        </Button>
      </DialogTrigger>

      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>{t("trader.uploadReceiptTitle")}</DialogTitle>
          <DialogDescription className="font-mono text-xs">{orderId}</DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor={`receipt-file-${orderId}`}>{t("trader.selectPdf")}</Label>
            <input
              id={`receipt-file-${orderId}`}
              type="file"
              accept="application/pdf"
              onChange={handleFileChange}
              className="block w-full cursor-pointer rounded-xl border border-white/15 bg-white/5 px-3 py-2 text-xs text-slate-200 file:mr-3 file:rounded-lg file:border-0 file:bg-sky-500/20 file:px-3 file:py-1 file:text-xs file:font-medium file:text-sky-200"
              required
            />
          </div>

          {file && previewUrl && (
            <div className="space-y-2">
              <div className="flex items-center justify-between text-xs text-slate-300">
                <span className="truncate font-medium">{file.name}</span>
                <span>{Math.ceil(file.size / 1024)} KB</span>
              </div>
              <iframe
                src={previewUrl}
                title={file.name}
                sandbox=""
                className="h-72 w-full rounded-xl border border-white/10 bg-white"
              />
            </div>
          )}

          {uploadMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}

          <Button type="submit" className="w-full" disabled={!file || uploadMutation.isPending}>
            {uploadMutation.isPending ? t("common.loading") : t("trader.submitReceipt")}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
