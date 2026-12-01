"use client";

import { useVerifyUser2faV1Auth2faVerifyPost } from "@generated/endpoints/auth/auth";
import {
  useEnableWallet2faV1Wallet2faEnablePost,
  useSetupWallet2faV1Wallet2faSetupPost,
} from "@generated/endpoints/wallet/wallet";
import {
  Alert,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Label,
} from "@p2p/ui";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { QrCodeSvg } from "@/shared/ui/qr-code-svg";

export function TotpSetupCard() {
  const { t } = useTranslation();
  const [enableCode, setEnableCode] = React.useState("");
  const [verifyCode, setVerifyCode] = React.useState("");
  const [copied, setCopied] = React.useState(false);

  const setupMutation = useSetupWallet2faV1Wallet2faSetupPost();
  const enableMutation = useEnableWallet2faV1Wallet2faEnablePost();
  const verifyMutation = useVerifyUser2faV1Auth2faVerifyPost();

  const handleCopySecret = async () => {
    const secret = setupMutation.data?.secret;
    if (!secret || typeof navigator === "undefined" || !navigator.clipboard) return;
    await navigator.clipboard.writeText(secret);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleEnable = (e: React.FormEvent) => {
    e.preventDefault();
    enableMutation.mutate({ data: { totp_code: enableCode.trim() } });
  };

  const handleVerify = (e: React.FormEvent) => {
    e.preventDefault();
    verifyMutation.mutate({ data: { totp_code: verifyCode.trim() } });
  };

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-4">
        <div>
          <CardTitle>{t("wallet.twoFaTitle")}</CardTitle>
          <CardDescription>{t("wallet.twoFaSubtitle")}</CardDescription>
        </div>
        <Button
          type="button"
          variant="glass"
          size="sm"
          onClick={() => setupMutation.mutate()}
          disabled={setupMutation.isPending}
        >
          {setupMutation.isPending ? t("common.loading") : t("wallet.twoFaSetupBtn")}
        </Button>
      </CardHeader>

      <CardContent className="space-y-6">
        {setupMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}

        {setupMutation.data && (
          <div className="grid gap-6 md:grid-cols-[auto_1fr] items-start rounded-xl border border-white/10 bg-white/5 p-4">
            <div className="rounded-xl bg-white p-2 shadow-sm">
              <QrCodeSvg value={setupMutation.data.provisioning_uri} size={168} />
            </div>

            <div className="space-y-4">
              <div className="space-y-1">
                <Label>{t("wallet.twoFaSecret")}</Label>
                <div className="flex items-center gap-2">
                  <code className="flex-1 rounded-lg bg-slate-950/60 px-3 py-2 font-mono text-xs text-sky-300 break-all">
                    {setupMutation.data.secret}
                  </code>
                  <Button type="button" variant="glass" size="sm" onClick={handleCopySecret}>
                    {copied ? t("common.copied") : t("common.copy")}
                  </Button>
                </div>
              </div>

              <form onSubmit={handleEnable} className="space-y-3">
                <div className="space-y-1">
                  <Label htmlFor="totp-enable-code">{t("wallet.twoFaConfirmLabel")}</Label>
                  <div className="flex gap-2">
                    <Input
                      id="totp-enable-code"
                      inputMode="numeric"
                      maxLength={6}
                      minLength={6}
                      placeholder="123456"
                      value={enableCode}
                      onChange={(e) => setEnableCode(e.target.value)}
                      required
                    />
                    <Button type="submit" disabled={enableMutation.isPending}>
                      {enableMutation.isPending ? t("common.loading") : t("wallet.twoFaEnableBtn")}
                    </Button>
                  </div>
                </div>
                {enableMutation.isSuccess && (
                  <Alert variant="success">{t("wallet.twoFaEnabled")}</Alert>
                )}
                {enableMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
              </form>
            </div>
          </div>
        )}

        <form onSubmit={handleVerify} className="space-y-3 border-t border-white/10 pt-4">
          <div className="space-y-1">
            <Label htmlFor="totp-verify-code">{t("wallet.twoFaVerifyLabel")}</Label>
            <div className="flex gap-2">
              <Input
                id="totp-verify-code"
                inputMode="numeric"
                maxLength={6}
                minLength={6}
                placeholder="123456"
                value={verifyCode}
                onChange={(e) => setVerifyCode(e.target.value)}
                required
              />
              <Button type="submit" variant="glass" disabled={verifyMutation.isPending}>
                {verifyMutation.isPending ? t("common.loading") : t("wallet.twoFaVerifyBtn")}
              </Button>
            </div>
          </div>
          {verifyMutation.data?.valid && (
            <Alert variant="success">{t("wallet.twoFaVerifySuccess")}</Alert>
          )}
          {verifyMutation.isError && <Alert variant="destructive">{t("common.error")}</Alert>}
        </form>
      </CardContent>
    </Card>
  );
}
