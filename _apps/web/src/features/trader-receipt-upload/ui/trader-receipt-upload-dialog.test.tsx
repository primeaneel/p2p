import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TraderReceiptUploadDialog } from "./trader-receipt-upload-dialog";

const uploadMutate = vi.fn();

vi.mock("@generated/endpoints/trader/trader", () => ({
  useUploadOrderReceiptV1TraderOrdersOrderIdReceiptPost: () => ({
    mutate: uploadMutate,
    isPending: false,
    isError: false,
  }),
}));

describe("TraderReceiptUploadDialog", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:http://localhost/receipt-preview");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  });

  it("previews selected PDF receipt and uploads multipart form data", async () => {
    const user = userEvent.setup();
    render(<TraderReceiptUploadDialog orderId="ord-tr-1" />);

    await user.click(screen.getByRole("button", { name: "trader.uploadReceipt" }));

    const pdfFile = new File(["%PDF-1.4"], "sbp-receipt.pdf", { type: "application/pdf" });
    const fileInput = screen.getByLabelText("trader.selectPdf");
    await user.upload(fileInput, pdfFile);

    expect(screen.getByText("sbp-receipt.pdf")).toBeInTheDocument();
    expect(screen.getByTitle("sbp-receipt.pdf")).toBeInTheDocument();

    const submitBtn = screen.getByRole("button", { name: "trader.submitReceipt" });
    fireEvent.submit(submitBtn.closest("form") as HTMLFormElement);
    expect(uploadMutate).toHaveBeenCalledWith({
      orderId: "ord-tr-1",
      data: { file: pdfFile },
    });
  });
});
