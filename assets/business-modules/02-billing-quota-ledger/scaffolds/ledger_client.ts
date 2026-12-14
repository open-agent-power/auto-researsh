export interface ReserveQuotaRequest {
  tenant_id: string;
  pool_id: string;
  run_id: string;
  idempotency_key: string;
  estimated_micro_usd: number;
}

export interface PoolSummary {
  pool_id: string;
  tenant_id: string;
  limit_micro_usd: number;
  reserved_micro_usd: number;
  settled_micro_usd: number;
  available_micro_usd: number;
  status: "active" | "exhausted" | "frozen";
}

export function formatMicroUSD(microUsd: number): string {
  const safe = Number.isFinite(microUsd) ? Math.trunc(microUsd) : 0;
  return `$${(safe / 1_000_000).toFixed(4)}`;
}

export class BillingLedgerClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(baseUrl: string, timeoutMs = 8000) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
  }

  async reserve(req: ReserveQuotaRequest): Promise<{ reservation_id: string; status: string }> {
    if (!Number.isInteger(req.estimated_micro_usd) || req.estimated_micro_usd < 0) {
      throw new Error("estimated_micro_usd must be a non-negative integer");
    }
    const res = await fetch(`${this.baseUrl}/api/v1/billing/reservations`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": req.idempotency_key,
      },
      body: JSON.stringify(req),
      signal: AbortSignal.timeout(this.timeoutMs),
    });
    if (!res.ok) {
      throw new Error(`Billing reserve failed: HTTP ${res.status}`);
    }
    return (await res.json()) as { reservation_id: string; status: string };
  }
}
