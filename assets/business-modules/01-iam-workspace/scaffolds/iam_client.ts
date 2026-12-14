export type WorkspaceRole = "owner" | "admin" | "member" | "viewer";

export interface PrincipalSummary {
  tenantId: string;
  subject: string;
  role: WorkspaceRole;
  scopes: string[];
}

export interface IssueAPIKeyRequest {
  tenantId: string;
  scopes: string[];
  expiresAt?: string;
}

export interface IssuedAPIKey {
  keyId: string;
  keyPrefix: string;
  plaintextOnce: string;
  createdAt: string;
}

export class IAMClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(baseUrl: string, timeoutMs = 8000) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
  }

  async issueAPIKey(
    bearerToken: string,
    req: IssueAPIKeyRequest,
    idempotencyKey: string,
  ): Promise<IssuedAPIKey> {
    const res = await fetch(`${this.baseUrl}/api/v1/iam/api-keys`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${bearerToken}`,
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify(req),
      signal: AbortSignal.timeout(this.timeoutMs),
    });
    if (!res.ok) {
      throw new Error(`IAM issueAPIKey failed: HTTP ${res.status}`);
    }
    return (await res.json()) as IssuedAPIKey;
  }

  async revokeAPIKey(bearerToken: string, keyId: string): Promise<void> {
    const res = await fetch(
      `${this.baseUrl}/api/v1/iam/api-keys/${encodeURIComponent(keyId)}/revoke`,
      {
        method: "POST",
        headers: { Authorization: `Bearer ${bearerToken}` },
        signal: AbortSignal.timeout(this.timeoutMs),
      },
    );
    if (!res.ok) {
      throw new Error(`IAM revokeAPIKey failed: HTTP ${res.status}`);
    }
  }
}
