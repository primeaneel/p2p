import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AuthProvider } from "@/app/providers";

import { TelegramAuthView } from "./telegram-auth-view";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  useParams: () => ({ locale: "ru" }),
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/shared/api/mutator", () => ({
  customInstance: vi.fn().mockResolvedValue({ bot_id: null }),
}));

describe("TelegramAuthView", () => {
  it("renders a single Telegram Sign In button and unconfigured notice when bot_id is missing", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <TelegramAuthView />
        </AuthProvider>
      </QueryClientProvider>,
    );

    expect(screen.getByRole("button", { name: "auth.telegramTitle" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Telegram WebApp initData")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("auth.telegramBotUnconfigured")).toBeInTheDocument();
    });
  });
});
