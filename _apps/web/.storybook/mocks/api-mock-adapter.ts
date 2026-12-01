import type { AxiosAdapter, AxiosResponse, InternalAxiosRequestConfig } from "axios";

function ok<T>(config: InternalAxiosRequestConfig, data: T): AxiosResponse<T> {
  return {
    data,
    status: 200,
    statusText: "OK",
    headers: {},
    config,
  };
}

export const storybookApiAdapter: AxiosAdapter = async (config) => {
  const url = config.url ?? "";
  const method = (config.method ?? "GET").toUpperCase();

  if (url.includes("/health/live")) {
    return ok(config, { status: "ok" });
  }

  if (url.includes("/v1/wallet/balances") || url.includes("/v1/wallet/balance")) {
    return ok(config, {
      available_usdt: "42850.300000",
      frozen_usdt: "1200.000000",
      deposit_trc20_address: "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb",
    });
  }

  if (url.includes("/v1/user/orders/quote")) {
    return ok(config, {
      amount_rub: "1500.00",
      rate_locked: "99.18",
      amount_usdt: "15.124000",
      service_fee_usdt: "0.151240",
      total_user_usdt: "15.275240",
    });
  }

  if (url.includes("/v1/user/orders") && method === "GET") {
    return ok(config, [
      {
        order_id: "ord-sb-101",
        status: "processing",
        amount_rub: "12000.00",
        rate_locked: "99.18",
        amount_usdt: "120.990000",
        service_fee_usdt: "1.209900",
        total_user_usdt: "122.199900",
        qr_payload: "https://qr.nspk.ru/AD100004",
        expires_at: new Date(Date.now() + 8 * 60 * 1000).toISOString(),
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      },
      {
        order_id: "ord-sb-102",
        status: "awaiting_receipt",
        amount_rub: "8500.00",
        rate_locked: "99.18",
        amount_usdt: "85.700000",
        service_fee_usdt: "0.857000",
        total_user_usdt: "86.557000",
        qr_payload: "https://qr.nspk.ru/AD100005",
        expires_at: new Date(Date.now() + 4 * 60 * 1000).toISOString(),
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      },
      {
        order_id: "ord-sb-103",
        status: "paid",
        amount_rub: "4500.00",
        rate_locked: "99.18",
        amount_usdt: "45.370000",
        service_fee_usdt: "0.453700",
        total_user_usdt: "45.823700",
        qr_payload: "https://qr.nspk.ru/AD100006",
        receipt_url: "https://example.com/receipt.pdf",
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      },
    ]);
  }

  if (url.includes("/v1/wallet/crypto-pay/status")) {
    return ok(config, {
      enabled: true,
      bot_username: "CryptoBot",
      app_name: "FluidP2P",
      balances: [{ currency_code: "USDT", available: "1250.00" }],
    });
  }

  if (url.includes("/v1/wallet/crypto-pay/invoice")) {
    return ok(config, {
      invoice_id: 90412,
      pay_url: "https://t.me/CryptoBot?start=IVdemo123",
      bot_invoice_url: "https://t.me/CryptoBot?start=IVdemo123",
      amount_usdt: "20.00",
      asset: "USDT",
      status: "active",
      created_at: new Date().toISOString(),
    });
  }

  if (url.includes("/v1/wallet/2fa/setup") || url.includes("/v1/trader/security/2fa/setup")) {
    return ok(config, {
      secret: "JBSWY3DPEHPK3PXP",
      provisioning_uri: "otpauth://totp/FluidP2P:demo?secret=JBSWY3DPEHPK3PXP&issuer=FluidP2P",
    });
  }

  if (url.includes("/v1/auth/2fa/verify")) {
    return ok(config, { valid: true });
  }

  if (url.includes("/v1/trader/banks") && method === "GET") {
    return ok(config, [
      {
        bank_account_id: "bank-1",
        bank_name: "Tinkoff",
        account_label: "*4242 Main",
        daily_limit_rub: "500000",
        daily_used_rub: "120000",
        is_active: true,
      },
      {
        bank_account_id: "bank-2",
        bank_name: "Sberbank",
        account_label: "*8819 Reserve",
        daily_limit_rub: "300000",
        daily_used_rub: "0",
        is_active: false,
      },
    ]);
  }

  if (url.includes("/dispute/messages") && method === "GET") {
    return ok(config, [
      {
        message_id: "msg-1",
        dispute_id: "disp-1",
        sender_type: "user",
        sender_id: "u-1",
        message: "Оплатил по СБП, чек приложен.",
        attachment_storage_key: null,
        created_at: new Date(Date.now() - 120_000).toISOString(),
      },
      {
        message_id: "msg-2",
        dispute_id: "disp-1",
        sender_type: "admin",
        sender_id: "adm-1",
        message: "Проверяем поступление средств, ожидайте.",
        attachment_storage_key: "disputes/receipt-check.pdf",
        created_at: new Date().toISOString(),
      },
    ]);
  }

  if (url.includes("/v1/admin/settings") && method === "GET") {
    return ok(config, {
      spread_platform: "0.02",
      service_fee_rate: "0.01",
      trader_reward_rate: "0.01",
      min_order_rub: "100.00",
      max_order_rub: "150000.00",
      min_withdrawal_usdt: "10.00",
      network_fee_usdt: "1.00",
      trader_min_available_usdt: "50.00",
      updated_at: new Date().toISOString(),
    });
  }

  if (url.includes("/v1/admin/traders") && method === "GET") {
    return ok(config, [
      {
        id: "tr-001",
        name: "AlphaDesk",
        api_key: "tr_live_alpha",
        spread_rate: "0.015",
        is_online: true,
        is_banned: false,
        created_at: new Date().toISOString(),
      },
      {
        id: "tr-002",
        name: "BetaLiquidity",
        api_key: "tr_live_beta",
        spread_rate: "0.020",
        is_online: false,
        is_banned: true,
        created_at: new Date().toISOString(),
      },
    ]);
  }

  if (url.includes("/v1/admin/withdrawals") && method === "GET") {
    return ok(config, [
      {
        withdrawal_id: "wd-001",
        owner_type: "trader",
        owner_id: "tr-001",
        target_address: "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb",
        amount_usdt: "250.000000",
        network_fee_usdt: "1.000000",
        status: "pending",
        tx_hash: null,
        failure_reason: null,
        created_at: new Date().toISOString(),
        completed_at: null,
      },
      {
        withdrawal_id: "wd-002",
        owner_type: "user",
        owner_id: "u-001",
        target_address: "TXYZopYRdj2D9XRtbG411XZZ3kM5VkAeBf",
        amount_usdt: "75.000000",
        network_fee_usdt: "1.000000",
        status: "completed",
        tx_hash: "0x9a8b7c6d5e4f3a2b1c",
        failure_reason: null,
        created_at: new Date().toISOString(),
        completed_at: new Date().toISOString(),
      },
    ]);
  }

  if (url.includes("/v1/admin/blockchain/energy/status")) {
    return ok(config, {
      hot_wallet_address: "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb",
      fee_station_enabled: true,
      provider: "TronSave",
      energy_limit: 200000,
      energy_used: 45000,
      energy_available: 155000,
      bandwidth_limit: 5000,
      bandwidth_used: 600,
      bandwidth_available: 4400,
      trx_balance: "1842.50",
      standard_transfer_energy_needed: 65000,
      new_account_transfer_energy_needed: 131000,
      savings_estimate_standard: {},
      savings_estimate_new_account: {},
    });
  }

  return ok(config, { ok: true });
};
