export interface FlagEvaluation {
  flag_key: string;
  enabled: boolean;
  variant: string;
  version: number;
  reason: string;
}

export interface SLOBudgetAlert {
  alert_id: string;
  service_name: string;
  slo_name: string;
  error_budget_remaining_bps: number;
  burn_rate_milli: number;
  severity: "page" | "ticket" | "resolved";
  status: "firing" | "acknowledged" | "resolved";
}

export class FeatureFlagsClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(baseUrl: string, timeoutMs = 4000) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
  }

  async evaluate(flagKey: string, tenantId: string, subjectId: string): Promise<FlagEvaluation> {
    try {
      const res = await fetch(`${this.baseUrl}/api/v1/flags/evaluate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ flag_key: flagKey, tenant_id: tenantId, subject_id: subjectId }),
        signal: AbortSignal.timeout(this.timeoutMs),
      });
      if (!res.ok) {
        return { flag_key: flagKey, enabled: false, variant: "control", version: 0, reason: `http_${res.status}_fallback` };
      }
      return (await res.json()) as FlagEvaluation;
    } catch {
      return { flag_key: flagKey, enabled: false, variant: "control", version: 0, reason: "timeout_safe_fallback" };
    }
  }
}
