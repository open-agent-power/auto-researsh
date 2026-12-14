export interface UploadCommitResult {
  object_id: string;
  blob_sha256: string;
  byte_size: number;
  sniffed_mime: string;
  deduplicated: boolean;
}

export async function sha256Hex(file: Blob): Promise<string> {
  const buf = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export class MediaUploadClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;

  constructor(baseUrl: string, timeoutMs = 15000) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
  }

  async uploadBlob(
    tenantId: string,
    file: File,
    idempotencyKey: string,
  ): Promise<UploadCommitResult> {
    const expectedSha = await sha256Hex(file);
    const sessionRes = await fetch(`${this.baseUrl}/api/v1/media/sessions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify({
        tenant_id: tenantId,
        idempotency_key: idempotencyKey,
        expected_sha256: expectedSha,
        expected_size: file.size,
        declared_mime: file.type || "application/octet-stream",
        filename: file.name,
      }),
      signal: AbortSignal.timeout(this.timeoutMs),
    });
    if (!sessionRes.ok) {
      throw new Error(`Create media session failed: HTTP ${sessionRes.status}`);
    }
    const session = (await sessionRes.json()) as { session_id: string };
    const putRes = await fetch(
      `${this.baseUrl}/api/v1/media/sessions/${encodeURIComponent(session.session_id)}/commit`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/octet-stream" },
        body: file,
        signal: AbortSignal.timeout(this.timeoutMs),
      },
    );
    if (!putRes.ok) {
      throw new Error(`Commit media upload failed: HTTP ${putRes.status}`);
    }
    return (await putRes.json()) as UploadCommitResult;
  }
}
