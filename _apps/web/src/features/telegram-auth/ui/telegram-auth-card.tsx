"use client";

import {
  useLoginUserV1AuthLoginPost,
  useTelegramOauthLoginV1AuthTelegramOauthPost,
} from "@generated/endpoints/auth/auth";
import type { TelegramOAuthRequest } from "@generated/model";
import { Alert, Button, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@p2p/ui";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";

interface TelegramWebAppWindow extends Window {
  Telegram?: {
    WebApp?: {
      initData?: string;
      initDataUnsafe?: {
        user?: {
          id?: number;
          username?: string;
          first_name?: string;
          photo_url?: string;
        };
      };
    };
  };
  onTelegramAuth?: (user: TelegramOAuthRequest) => void;
}

const BOT_USERNAME =
  (typeof process !== "undefined" ? process.env.NEXT_PUBLIC_TELEGRAM_BOT_USERNAME : undefined) ??
  "";

function subscribeNoop() {
  return () => {};
}

function getTelegramInitData(): string {
  if (typeof window === "undefined") return "";
  return (window as TelegramWebAppWindow).Telegram?.WebApp?.initData ?? "";
}

function getTelegramOAuthParams(): TelegramOAuthRequest | null {
  if (typeof window === "undefined") return null;
  const params = new URLSearchParams(window.location.search);
  const idStr = params.get("id");
  const authDateStr = params.get("auth_date");
  const hash = params.get("hash");
  if (!idStr || !authDateStr || !hash) return null;
  const id = Number(idStr);
  const authDate = Number(authDateStr);
  if (!Number.isFinite(id) || !Number.isFinite(authDate)) return null;

  return {
    id,
    auth_date: authDate,
    hash,
    first_name: params.get("first_name"),
    last_name: params.get("last_name"),
    username: params.get("username"),
    photo_url: params.get("photo_url"),
  };
}

export function TelegramAuthCard({ onSuccess }: { onSuccess?: (msg: string) => void }) {
  const { t } = useTranslation();
  const { setTokens, setUserProfile } = useAuth();
  const widgetContainerRef = React.useRef<HTMLDivElement | null>(null);
  const oauthHandledRef = React.useRef(false);

  const initData = React.useSyncExternalStore(subscribeNoop, getTelegramInitData, () => "");
  const oauthParams = React.useSyncExternalStore(subscribeNoop, getTelegramOAuthParams, () => null);

  const webAppLoginMutation = useLoginUserV1AuthLoginPost({
    mutation: {
      onSuccess: (data) => {
        setTokens(data.access_token, data.refresh_token);
        const tgUser = (window as TelegramWebAppWindow).Telegram?.WebApp?.initDataUnsafe?.user;
        setUserProfile({
          avatarUrl: tgUser?.photo_url ?? null,
          displayName:
            tgUser?.username ?? tgUser?.first_name ?? data.user?.telegram_username ?? null,
        });
        onSuccess?.(t("auth.tokenSaved"));
      },
    },
  });

  const oauthLoginMutation = useTelegramOauthLoginV1AuthTelegramOauthPost({
    mutation: {
      onSuccess: (data, variables) => {
        setTokens(data.access_token, data.refresh_token);
        setUserProfile({
          avatarUrl: variables.data.photo_url ?? null,
          displayName:
            variables.data.username ??
            variables.data.first_name ??
            data.user?.telegram_username ??
            null,
        });
        onSuccess?.(t("auth.tokenSaved"));
      },
    },
  });

  React.useEffect(() => {
    if (oauthParams && !oauthHandledRef.current) {
      oauthHandledRef.current = true;
      oauthLoginMutation.mutate({ data: oauthParams });
    }
  }, [oauthParams, oauthLoginMutation]);

  React.useEffect(() => {
    if (!BOT_USERNAME || !widgetContainerRef.current) return;
    const container = widgetContainerRef.current;
    const win = window as TelegramWebAppWindow;

    win.onTelegramAuth = (user: TelegramOAuthRequest) => {
      oauthLoginMutation.mutate({ data: user });
    };

    const script = document.createElement("script");
    script.src = "https://telegram.org/js/telegram-widget.js?22";
    script.async = true;
    script.dataset.telegramLogin = BOT_USERNAME;
    script.dataset.size = "large";
    script.dataset.radius = "12";
    script.dataset.onauth = "onTelegramAuth(user)";
    script.dataset.requestAccess = "write";
    container.replaceChildren(script);

    return () => {
      delete win.onTelegramAuth;
      container.replaceChildren();
    };
  }, [oauthLoginMutation]);

  const isPending = webAppLoginMutation.isPending || oauthLoginMutation.isPending;
  const isError = webAppLoginMutation.isError || oauthLoginMutation.isError;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("auth.telegramTitle")}</CardTitle>
        <CardDescription>{t("auth.telegramSubtitle")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {isError && <Alert variant="destructive">{t("common.error")}</Alert>}

        {initData ? (
          <Button
            type="button"
            className="w-full"
            disabled={isPending}
            onClick={() => webAppLoginMutation.mutate({ data: { init_data: initData } })}
          >
            {isPending ? t("common.loading") : t("auth.telegramWebAppBtn")}
          </Button>
        ) : (
          <p className="text-xs text-slate-400">{t("auth.telegramWebAppUnavailable")}</p>
        )}

        {BOT_USERNAME ? (
          <div className="flex flex-col items-start gap-2 pt-2">
            <span className="text-xs font-medium text-slate-300">
              {t("auth.telegramOAuthLabel")}
            </span>
            <div ref={widgetContainerRef} />
          </div>
        ) : (
          <p className="text-xs text-slate-400">{t("auth.telegramBotUnconfigured")}</p>
        )}
      </CardContent>
    </Card>
  );
}
