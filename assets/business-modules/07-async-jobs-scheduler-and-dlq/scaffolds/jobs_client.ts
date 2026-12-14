export type JobState = "pending" | "leased" | "completed" | "retry_wait" | "dead_letter";

export interface DLQEntrySummary {
  dlq_id: string;
  job_id: string;
  queue_name: string;
  failure_reason: string;
  replay_count: number;
  quarantined_at: string;
}

export class AsyncJobsClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(baseUrl: string, timeoutMs = 8000) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
  }

  async replayDLQ(
    dlqId: string,
    actorId: string,
    idempotencyKey: string,
  ): Promise<{ outcome: string; job_id: string }> {
    const res = await fetch(
      `${this.baseUrl}/api/v1/jobs/dlq/${encodeURIComponent(dlqId)}/replay`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify({ dlq_id: dlqId, actor_id: actorId, idempotency_key: idempotency_keyOr(idempotencyKey) }),
        signal: AbortSignal.timeout(this.timeoutMs),
      },
    );
    if (!res.ok) {
      throw new Error(`DLQ replay failed: HTTP ${res.status}`);
    }
    return (await res.json()) as { outcome: string; job_id: string };
  }
}

function idempotency_keyOr(key: string): string {
  return key.trim();
}
