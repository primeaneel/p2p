"use client";

import {
  useGetTelegramConfigV1AuthTelegramConfigGet,
  useLoginUserV1AuthLoginPost,
  useRegisterUserV1AuthRegisterPost,
  useTelegramOauthLoginV1AuthTelegramOauthPost,
} from "@generated/endpoints/auth/auth";
import type { TelegramOAuthRequest, TokenResponse } from "@generated/model";
import {
  Alert,
  AlertDescription,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  toast,
} from "@p2p/ui";
import { ArrowLeft, Send } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";
import { DEFAULT_LOCALE, isValidLocale } from "@/shared/config/i18n/settings";
import { getApiErrorMessage } from "@/shared/lib/error";

interface TelegramWebAppWindow extends Window {
  Telegram?: {
    WebApp?: {
      initData?: string;
      ready?: () => void;
    };
  };
}

function subscribeNoop() {
  return () => {};
}

function getWebAppInitData(): string {
  if (typeof window === "undefined") return "";
  return (window as TelegramWebAppWindow).Telegram?.WebApp?.initData ?? "";
}

function parseTelegramHashResult(): TelegramOAuthRequest | null {
  if (typeof window === "undefined") return null;
  const hash = window.location.hash;
  if (!hash.startsWith("#tgAuthResult=")) return null;
  const encoded = hash.slice("#tgAuthResult=".length).trim();
  if (!encoded) return null;

  try {
    const base64 = encoded.replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, "=");
    const jsonStr = atob(padded);
    const parsed = JSON.parse(jsonStr) as Partial<TelegramOAuthRequest>;
    if (
      typeof parsed.id === "number" &&
      typeof parsed.auth_date === "number" &&
      typeof parsed.hash === "string"
    ) {
      return {
        id: parsed.id,
        auth_date: parsed.auth_date,
        hash: parsed.hash,
        first_name: parsed.first_name ?? null,
        last_name: parsed.last_name ?? null,
        username: parsed.username ?? null,
        photo_url: parsed.photo_url ?? null,
      };
    }
  } catch {
    return null;
  }
  return null;
}

/** Single-button Telegram Sign In supporting Telegram WebApp initData and direct OAuth redirect. */
export function TelegramAuthView() {
  const { t } = useTranslation();
  const router = useRouter();
  const searchParams = useSearchParams();
  const params = useParams<{ locale?: string }>();
  const locale = params?.locale && isValidLocale(params.locale) ? params.locale : DEFAULT_LOCALE;
  const { setTokens, setUserProfile } = useAuth();

  const detectedInitData = React.useSyncExternalStore(subscribeNoop, getWebAppInitData, () => "");
  const handledCallbackRef = React.useRef(false);

  const configQuery = useGetTelegramConfigV1AuthTelegramConfigGet({
    query: { retry: false },
  });
  const oauthMutation = useTelegramOauthLoginV1AuthTelegramOauthPost();
  const loginMutation = useLoginUserV1AuthLoginPost();
  const registerMutation = useRegisterUserV1AuthRegisterPost();

  const completeAuth = React.useCallback(
    (res: TokenResponse, fallbackProfile?: { displayName?: string; avatarUrl?: string | null }) => {
      setTokens(res.access_token, res.refresh_token);
      setUserProfile({
        displayName: res.user?.telegram_username ?? fallbackProfile?.displayName ?? null,
        avatarUrl: fallbackProfile?.avatarUrl ?? null,
      });
      toast.success(t("auth.tokenSaved"));
      router.push(`/${locale}/${res.user?.role === "trader" ? "trader" : "user"}`);
    },
    [locale, router, setTokens, setUserProfile, t],
  );

  const handleTelegramOAuth = React.useCallback(
    async (payload: TelegramOAuthRequest) => {
      try {
        const res = await oauthMutation.mutateAsync({ data: payload });
        const displayName =
          payload.username ??
          ([payload.first_name, payload.last_name].filter(Boolean).join(" ") || undefined);
        completeAuth(res, { displayName, avatarUrl: payload.photo_url });
      } catch (err) {
        toast.error(getApiErrorMessage(err, t("common.error")));
      }
    },
    [completeAuth, oauthMutation, t],
  );

  // Handle redirect callback parameters (?id=... or #tgAuthResult=...) after Telegram OAuth
  React.useEffect(() => {
    if (handledCallbackRef.current) return;

    const hashPayload = parseTelegramHashResult();
    if (hashPayload) {
      handledCallbackRef.current = true;
      void handleTelegramOAuth(hashPayload);
      return;
    }

    const idRaw = searchParams?.get("id");
    const authDateRaw = searchParams?.get("auth_date");
    const hash = searchParams?.get("hash");
    if (!idRaw || !authDateRaw || !hash) return;

    const id = Number(idRaw);
    const authDate = Number(authDateRaw);
    if (!Number.isFinite(id) || !Number.isFinite(authDate)) return;

    handledCallbackRef.current = true;
    void handleTelegramOAuth({
      id,
      auth_date: authDate,
      hash,
      first_name: searchParams?.get("first_name"),
      last_name: searchParams?.get("last_name"),
      username: searchParams?.get("username"),
      photo_url: searchParams?.get("photo_url"),
    });
  }, [handleTelegramOAuth, searchParams]);

  const botId = configQuery.data?.bot_id ?? null;

  const handleTelegramSignIn = async () => {
    const initData = detectedInitData.trim();
    if (initData) {
      try {
        const res = await loginMutation.mutateAsync({ data: { init_data: initData } });
        completeAuth(res);
      } catch {
        try {
          const res = await registerMutation.mutateAsync({
            data: { init_data: initData, role: "user" },
          });
          completeAuth(res);
        } catch (err) {
          toast.error(getApiErrorMessage(err, t("common.error")));
        }
      }
      return;
    }

    if (!botId || typeof window === "undefined") {
      toast.error(t("auth.telegramBotUnconfigured"));
      return;
    }

    const origin = window.location.origin;
    const returnTo = `${origin}/${locale}/auth/telegram`;
    const authUrl = new URL("https://oauth.telegram.org/auth");
    authUrl.searchParams.set("bot_id", botId);
    authUrl.searchParams.set("origin", origin);
    authUrl.searchParams.set("request_access", "write");
    authUrl.searchParams.set("return_to", returnTo);
    window.location.assign(authUrl.toString());
  };

  const isBusy = oauthMutation.isPending || loginMutation.isPending || registerMutation.isPending;
  const isReady = Boolean(detectedInitData || botId);

  return (
    <Card className="mx-auto max-w-md">
      <CardHeader>
        <div className="mb-1">
          <Button asChild size="xs" variant="ghost">
            <Link href={`/${locale}/auth`}>
              <ArrowLeft className="size-3.5" />
              {t("nav.auth")}
            </Link>
          </Button>
        </div>
        <CardTitle>{t("auth.telegramTitle")}</CardTitle>
        <CardDescription>{t("auth.telegramSubtitle")}</CardDescription>
      </CardHeader>

      <CardContent className="space-y-4">
        <Button
          type="button"
          className="w-full"
          disabled={isBusy || (!isReady && !configQuery.isLoading)}
          onClick={() => void handleTelegramSignIn()}
        >
          <Send className="size-4" />
          {t("auth.telegramTitle")}
        </Button>

        {!configQuery.isLoading && !isReady ? (
          <Alert>
            <AlertDescription className="text-xs">
              {t("auth.telegramBotUnconfigured")}
            </AlertDescription>
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}
