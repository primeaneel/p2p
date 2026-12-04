"use client";

import {
  useLoginUserV1AuthLoginPost,
  useRegisterUserV1AuthRegisterPost,
} from "@generated/endpoints/auth/auth";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Separator,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  toast,
} from "@p2p/ui";
import { Send } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";
import { DEFAULT_LOCALE, isValidLocale } from "@/shared/config/i18n/settings";
import { getApiErrorMessage } from "@/shared/lib/error";

/** Compact MVP authentication card supporting Login, Register, and Trader Key. */
export function AuthView() {
  const { t } = useTranslation();
  const router = useRouter();
  const params = useParams<{ locale?: string }>();
  const locale = params?.locale && isValidLocale(params.locale) ? params.locale : DEFAULT_LOCALE;
  const { setTokens, setTraderKey, setUserProfile } = useAuth();

  const [username, setUsername] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [role, setRole] = React.useState<"user" | "trader">("user");
  const [traderKeyInput, setTraderKeyInput] = React.useState("");

  const loginMutation = useLoginUserV1AuthLoginPost();
  const registerMutation = useRegisterUserV1AuthRegisterPost();

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await loginMutation.mutateAsync({
        data: { username: username.trim(), password },
      });
      setTokens(res.access_token, res.refresh_token);
      setUserProfile({ displayName: res.user?.telegram_username ?? username.trim() });
      toast.success(t("auth.tokenSaved"));
      router.push(`/${locale}/${res.user?.role === "trader" ? "trader" : "user"}`);
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await registerMutation.mutateAsync({
        data: { telegram_username: username.trim(), password, role },
      });
      setTokens(res.access_token, res.refresh_token);
      setUserProfile({ displayName: res.user?.telegram_username ?? username.trim() });
      toast.success(t("auth.tokenSaved"));
      router.push(`/${locale}/${role === "trader" ? "trader" : "user"}`);
    } catch (err) {
      toast.error(getApiErrorMessage(err, t("common.error")));
    }
  };

  const handleTraderKey = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = traderKeyInput.trim();
    if (!trimmed) return;
    setTraderKey(trimmed);
    toast.success(t("auth.tokenSaved"));
    router.push(`/${locale}/trader`);
  };

  return (
    <Card className="mx-auto max-w-md">
      <CardHeader>
        <CardTitle>{t("auth.title")}</CardTitle>
        <CardDescription>{t("auth.subtitle")}</CardDescription>
      </CardHeader>
      <CardContent>
        <Tabs defaultValue="login">
          <TabsList className="w-full">
            <TabsTrigger value="login">{t("auth.loginTab")}</TabsTrigger>
            <TabsTrigger value="register">{t("auth.registerTab")}</TabsTrigger>
            <TabsTrigger value="trader">{t("auth.traderTab")}</TabsTrigger>
          </TabsList>

          <TabsContent value="login">
            <form onSubmit={(e) => void handleLogin(e)} className="space-y-3 pt-2">
              <div className="space-y-1.5">
                <Label htmlFor="login-username">Username</Label>
                <Input
                  id="login-username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="login-password">{t("auth.password")}</Label>
                <Input
                  id="login-password"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </div>
              <Button type="submit" className="w-full" disabled={loginMutation.isPending}>
                {t("auth.loginBtn")}
              </Button>
            </form>
          </TabsContent>

          <TabsContent value="register">
            <form onSubmit={(e) => void handleRegister(e)} className="space-y-3 pt-2">
              <div className="space-y-1.5">
                <Label htmlFor="reg-username">Username</Label>
                <Input
                  id="reg-username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="reg-password">{t("auth.password")}</Label>
                <Input
                  id="reg-password"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label>{t("auth.role")}</Label>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant={role === "user" ? "default" : "outline"}
                    onClick={() => setRole("user")}
                  >
                    user
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant={role === "trader" ? "default" : "outline"}
                    onClick={() => setRole("trader")}
                  >
                    trader
                  </Button>
                </div>
              </div>
              <Button type="submit" className="w-full" disabled={registerMutation.isPending}>
                {t("auth.registerBtn")}
              </Button>
            </form>
          </TabsContent>

          <TabsContent value="trader">
            <form onSubmit={handleTraderKey} className="space-y-3 pt-2">
              <div className="space-y-1.5">
                <Label htmlFor="trader-key">{t("auth.traderKey")}</Label>
                <Input
                  id="trader-key"
                  value={traderKeyInput}
                  onChange={(e) => setTraderKeyInput(e.target.value)}
                  placeholder="tr_..."
                  required
                />
              </div>
              <Button type="submit" className="w-full">
                {t("auth.saveTraderKey")}
              </Button>
            </form>
          </TabsContent>
        </Tabs>

        <Separator className="my-4" />

        <Button asChild variant="outline" className="w-full">
          <Link href={`/${locale}/auth/telegram`}>
            <Send className="size-4" />
            {t("auth.telegramTitle")}
          </Link>
        </Button>
      </CardContent>
    </Card>
  );
}
