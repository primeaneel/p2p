import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { QrCodeSvg } from "./qr-code-svg";

describe("QrCodeSvg", () => {
  it("renders accessible QR SVG for payload", () => {
    render(<QrCodeSvg value="https://qr.nspk.ru/AD100004" size={120} />);
    const svg = screen.getByRole("img", { name: "QR Code" });
    expect(svg).toBeInTheDocument();
    expect(svg).toHaveAttribute("width", "120");
  });
});
