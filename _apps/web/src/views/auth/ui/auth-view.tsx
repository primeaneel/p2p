"use client";

import {
  useLoginUserV1AuthLoginPost,
  useRegisterUserV1AuthRegisterPost,
  useTraderLoginV1AuthTokenTraderPost,
} from "@generated/endpoints/auth/auth";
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
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@p2p/ui";
import * as React from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "@/app/providers";
import { TelegramAuthCard } from "@/features/telegram-auth";

export function AuthView() {
  const { t } = useTranslation();
  const { setTokens, setTraderKey, traderKey } = useAuth();

  const [username, setUsername] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [role, setRole] = React.useState("user");
  const [traderInput, setTraderInput] = React.useState(traderKey ?? "");
  const [traderPassword, setTraderPassword] = React.useState("");
  const [message, setMessage] = React.useState<string | null>(null);

  const loginMutation = useLoginUserV1AuthLoginPost({
    mutation: {
      onSuccess: (data) => {
        setTokens(data.access_token, data.refresh_token);
        setMessage(t("auth.tokenSaved"));
      },
    },
  });

  const registerMutation = useRegisterUserV1AuthRegisterPost({
    mutation: {
      onSuccess: (data) => {
        setTokens(data.access_token, data.refresh_token);
        setMessage(t("auth.tokenSaved"));
      },
    },
  });

  const traderLoginMutation = useTraderLoginV1AuthTokenTraderPost({
    mutation: {
      onSuccess: (data) => {
        setTokens(data.access_token, data.refresh_token);
        setTraderKey(traderInput.trim() || null);
        setMessage(t("auth.tokenSaved"));
      },
    },
  });

  const handleLogin = (e: React.FormEvent) => {
    e.preventDefault();
    setMessage(null);
    loginMutation.mutate({ data: { username, password } });
  };

  const handleRegister = (e: React.FormEvent) => {
    e.preventDefault();
    setMessage(null);
    registerMutation.mutate({
      data: { telegram_username: username, password, role },
    });
  };

  const handleSaveTraderKey = (e: React.FormEvent) => {
    e.preventDefault();
    setMessage(null);
    const trimmedKey = traderInput.trim();
    if (trimmedKey && traderPassword) {
      traderLoginMutation.mutate({
        data: { api_key: trimmedKey, password: traderPassword },
      });
      return;
    }
    setTraderKey(trimmedKey || null);
    setMessage(t("auth.tokenSaved"));
  };

  return (
    <div className="mx-auto max-w-lg space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold text-white">{t("auth.title")}</h1>
        <p className="text-sm text-slate-300">{t("auth.subtitle")}</p>
      </div>

      {message && <Alert variant="success">{message}</Alert>}
      {(loginMutation.isError || registerMutation.isError || traderLoginMutation.isError) && (
        <Alert variant="destructive">{t("common.error")}</Alert>
      )}

      <TelegramAuthCard onSuccess={setMessage} />

      <Tabs defaultValue="login" className="w-full">
        <TabsList className="grid w-full grid-cols-3">
          <TabsTrigger value="login">{t("auth.loginTab")}</TabsTrigger>
          <TabsTrigger value="register">{t("auth.registerTab")}</TabsTrigger>
          <TabsTrigger value="trader">{t("auth.traderTab")}</TabsTrigger>
        </TabsList>

        <TabsContent value="login">
          <Card>
            <CardHeader>
              <CardTitle>{t("auth.loginTab")}</CardTitle>
              <CardDescription>/v1/auth/login</CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleLogin} className="space-y-4">
                <div className="space-y-2">
                  <Label htmlFor="login-username">Username</Label>
                  <Input
                    id="login-username"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    required
                  />
                </div>
                <div className="space-y-2">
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
                  {loginMutation.isPending ? t("common.loading") : t("auth.loginBtn")}
                </Button>
              </form>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="register">
          <Card>
            <CardHeader>
              <CardTitle>{t("auth.registerTab")}</CardTitle>
              <CardDescription>/v1/auth/register</CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleRegister} className="space-y-4">
                <div className="space-y-2">
                  <Label htmlFor="reg-username">Username</Label>
                  <Input
                    id="reg-username"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    required
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="reg-password">{t("auth.password")}</Label>
                  <Input
                    id="reg-password"
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="reg-role">{t("auth.role")}</Label>
                  <Input id="reg-role" value={role} onChange={(e) => setRole(e.target.value)} />
                </div>
                <Button type="submit" className="w-full" disabled={registerMutation.isPending}>
                  {registerMutation.isPending ? t("common.loading") : t("auth.registerBtn")}
                </Button>
              </form>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="trader">
          <Card>
            <CardHeader>
              <CardTitle>{t("auth.traderTab")}</CardTitle>
              <CardDescription>X-Trader-Key</CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleSaveTraderKey} className="space-y-4">
                <div className="space-y-2">
                  <Label htmlFor="trader-key-input">{t("auth.traderKey")}</Label>
                  <Input
                    id="trader-key-input"
                    value={traderInput}
                    onChange={(e) => setTraderInput(e.target.value)}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="trader-password-input">{t("auth.traderPassword")}</Label>
                  <Input
                    id="trader-password-input"
                    type="password"
                    value={traderPassword}
                    onChange={(e) => setTraderPassword(e.target.value)}
                  />
                </div>
                <Button type="submit" className="w-full" disabled={traderLoginMutation.isPending}>
                  {traderLoginMutation.isPending ? t("common.loading") : t("auth.saveTraderKey")}
                </Button>
              </form>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}
