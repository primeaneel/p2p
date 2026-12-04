import { describe, expect, it } from "vitest";

import { getApiErrorMessage } from "./error";

describe("getApiErrorMessage", () => {
  it("formats structured API error envelope", () => {
    const err = {
      response: {
        data: {
          error: {
            code: "QR_DUPLICATE",
            message: "QR code has already been submitted",
          },
        },
      },
    };
    expect(getApiErrorMessage(err)).toBe("QR_DUPLICATE: QR code has already been submitted");
  });

  it("extracts FastAPI detail string or validation item", () => {
    expect(getApiErrorMessage({ response: { data: { detail: "Not found" } } })).toBe("Not found");
    expect(
      getApiErrorMessage({ response: { data: { detail: [{ msg: "Field required" }] } } }),
    ).toBe("Field required");
  });

  it("falls back cleanly", () => {
    expect(getApiErrorMessage(new Error("Boom"))).toBe("Boom");
    expect(getApiErrorMessage(null, "Default error")).toBe("Default error");
  });
});
