export type DisclosureLevel = "L0" | "L1" | "L2" | "L3";

export interface ScopedRecallHit {
  id: string;
  title: string;
  vertical: string;
  disclosure_level: DisclosureLevel;
  score: number;
  preview: string;
}

export class KnowledgeClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(baseUrl: string, timeoutMs = 8000) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
  }

  async searchScoped(query: string, stack = "", limit = 5): Promise<ScopedRecallHit[]> {
    const safeLimit = Math.min(Math.max(1, Math.trunc(limit)), 20);
    const params = new URLSearchParams({
      q: query,
      stack,
      limit: String(safeLimit),
    });
    const res = await fetch(`${this.baseUrl}/api/v1/search?${params.toString()}`, {
      signal: AbortSignal.timeout(this.timeoutMs),
    });
    if (!res.ok) {
      throw new Error(`Knowledge search failed: HTTP ${res.status}`);
    }
    const body = (await res.json()) as { hits?: ScopedRecallHit[] };
    return body.hits ?? [];
  }
}
