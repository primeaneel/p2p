import { expect, test } from "@playwright/test";

test.describe("Critical P2P Web Client Flows", () => {
  test("switches locale between /ru and /en", async ({ page }) => {
    await page.goto("/ru");
    await expect(page).toHaveURL(/\/ru$/);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    await page.getByRole("link", { name: "EN" }).click();
    await expect(page).toHaveURL(/\/en$/);
  });

  test("quotes and creates an SBP QR payment order on /en/user", async ({ page }) => {
    const orders: Array<Record<string, unknown>> = [];

    await page.addInitScript(() => {
      localStorage.setItem("p2p_access_token", "e2e-jwt-token");
    });

    await page.route("**/v1/user/orders**", async (route) => {
      const req = route.request();
      const url = req.url();
      if (url.includes("/estimate")) {
        await route.fulfill({
          json: {
            amount_rub: "1500.00",
            rate_locked: "100.00",
            amount_usdt: "15.000000",
            service_fee_usdt: "0.150000",
            total_user_usdt: "15.150000",
          },
        });
        return;
      }
      if (req.method() === "POST") {
        const created = {
          order_id: "ord-e2e-001",
          status: "created",
          amount_rub: "1500.00",
          rate_locked: "100.00",
          amount_usdt: "15.000000",
          service_fee_usdt: "0.150000",
          total_user_usdt: "15.150000",
          qr_payload: "https://qr.nspk.ru/AD100004",
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        };
        orders.push(created);
        await route.fulfill({ status: 201, json: created });
        return;
      }
      await route.fulfill({ json: orders });
    });

    await page.goto("/en/user");
    await page.fill("#qr-payload", "https://qr.nspk.ru/AD100004");
    await page.fill("#amount-rub", "1500.00");

    await page.getByRole("button", { name: "Get Quote" }).click();
    await expect(page.getByText(/15\.150000/)).toBeVisible();

    await page.getByRole("button", { name: "Create Order" }).click();
    await expect(page.getByText("ord-e2e-001")).toBeVisible();
  });

  test("toggles trader shift and accepts an order from FCFS pool", async ({ page }) => {
    let isOnline = false;
    const pool = [
      {
        order_id: "ord-pool-1",
        status: "created",
        amount_rub: "2500.00",
        amount_usdt: "25.000000",
      },
    ];
    const myOrders: Array<Record<string, unknown>> = [];

    await page.addInitScript(() => {
      localStorage.setItem("p2p_trader_key", "e2e-trader-key");
    });

    await page.route("**/v1/trader/me", async (route) => {
      await route.fulfill({
        json: {
          trader_id: "tr-1",
          name: "Trader One",
          available_usdt: "100.000000",
          frozen_usdt: "0.000000",
          is_online: isOnline,
        },
      });
    });
    await page.route("**/v1/trader/shift", async (route) => {
      isOnline = !isOnline;
      await route.fulfill({ json: { is_online: isOnline } });
    });
    await page.route("**/v1/trader/orders**", async (route) => {
      const url = route.request().url();
      if (url.includes("/pool")) {
        await route.fulfill({ json: pool });
        return;
      }
      if (url.includes("/ord-pool-1/accept")) {
        pool.length = 0;
        const accepted = {
          order_id: "ord-pool-1",
          status: "processing",
          amount_rub: "2500.00",
          amount_usdt: "25.000000",
        };
        myOrders.push(accepted);
        await route.fulfill({ json: accepted });
        return;
      }
      if (url.includes("/ord-pool-1/qr")) {
        await route.fulfill({
          json: {
            qr_payload: "https://qr.nspk.ru/AD100004",
            deep_link: "https://qr.nspk.ru/AD100004",
          },
        });
        return;
      }
      await route.fulfill({ json: myOrders });
    });

    await page.goto("/en/trader");
    await page.getByRole("switch", { name: "Toggle Shift" }).click();
    await expect(page.getByText("Online", { exact: true })).toBeVisible();

    await page.getByRole("button", { name: "Accept" }).click();
    await expect(page.getByText("Processing").first()).toBeVisible();
  });
});
