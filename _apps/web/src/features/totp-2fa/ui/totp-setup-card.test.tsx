import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TotpSetupCard } from "./totp-setup-card";

const setupMutate = vi.fn();
const enableMutate = vi.fn();
const verifyMutate = vi.fn();

let mockSetupData: { secret: string; provisioning_uri: string } | undefined;
let mockEnableSuccess = false;
let mockVerifyData: { valid: boolean } | undefined;

vi.mock("@generated/endpoints/wallet/wallet", () => ({
  useSetupWallet2faV1Wallet2faSetupPost: () => ({
    mutate: setupMutate,
    data: mockSetupData,
    isPending: false,
    isError: false,
  }),
  useEnableWallet2faV1Wallet2faEnablePost: () => ({
    mutate: enableMutate,
    isPending: false,
    isSuccess: mockEnableSuccess,
    isError: false,
  }),
}));

vi.mock("@generated/endpoints/auth/auth", () => ({
  useVerifyUser2faV1Auth2faVerifyPost: () => ({
    mutate: verifyMutate,
    data: mockVerifyData,
    isPending: false,
    isError: false,
  }),
}));

describe("TotpSetupCard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockSetupData = undefined;
    mockEnableSuccess = false;
    mockVerifyData = undefined;
  });

  it("triggers 2FA setup and renders QR code and secret when setup data is available", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<TotpSetupCard />);

    await user.click(screen.getByRole("button", { name: "wallet.twoFaSetupBtn" }));
    expect(setupMutate).toHaveBeenCalledTimes(1);

    mockSetupData = {
      secret: "JBSWY3DPEHPK3PXP",
      provisioning_uri: "otpauth://totp/P2P:alice?secret=JBSWY3DPEHPK3PXP&issuer=P2P",
    };
    mockEnableSuccess = true;
    rerender(<TotpSetupCard />);

    expect(screen.getByRole("img", { name: "QR Code" })).toBeInTheDocument();
    expect(screen.getByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();

    const enableInput = screen.getByLabelText("wallet.twoFaConfirmLabel");
    await user.type(enableInput, "123456");
    await user.click(screen.getByRole("button", { name: "wallet.twoFaEnableBtn" }));

    expect(enableMutate).toHaveBeenCalledWith({ data: { totp_code: "123456" } });
    expect(screen.getByText("wallet.twoFaEnabled")).toBeInTheDocument();
  });

  it("verifies an existing 2FA code", async () => {
    const user = userEvent.setup();
    mockVerifyData = { valid: true };
    render(<TotpSetupCard />);

    await user.type(screen.getByLabelText("wallet.twoFaVerifyLabel"), "654321");
    await user.click(screen.getByRole("button", { name: "wallet.twoFaVerifyBtn" }));

    expect(verifyMutate).toHaveBeenCalledWith({ data: { totp_code: "654321" } });
    expect(screen.getByText("wallet.twoFaVerifySuccess")).toBeInTheDocument();
  });
});
