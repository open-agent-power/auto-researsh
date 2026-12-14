export interface WebhookEndpointSummary {
  endpoint_id: string;
  target_url: string;
  subscribed_events: string[];
  enabled: boolean;
}

export interface AuditTrailEntry {
  audit_seq: number;
  audit_id: string;
  actor_id: string;
  action: string;
  resource_type: string;
  resource_id: string;
  prev_hash: string;
  entry_hash: string;
  recorded_at: string;
}

export class NotificationAuditClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(baseUrl: string, timeoutMs = 8000) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
  }

  async listAuditTrail(tenantId: string, limit = 50): Promise<AuditTrailEntry[]> {
    const safeLimit = Math.min(Math.max(1, Math.trunc(limit)), 200);
    const url = `${this.baseUrl}/api/v1/audit?tenant_id=${encodeURIComponent(tenantId)}&limit=${safeLimit}`;
    const res = await fetch(url, { signal: AbortSignal.timeout(this.timeoutMs) });
    if (!res.ok) {
      throw new Error(`Audit trail query failed: HTTP ${res.status}`);
    }
    return (await res.json()) as AuditTrailEntry[];
  }
}
