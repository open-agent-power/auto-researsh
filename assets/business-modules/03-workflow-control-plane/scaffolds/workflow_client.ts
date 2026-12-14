export type WorkflowStage =
  | "INTAKE"
  | "PREFLIGHT"
  | "EXECUTING"
  | "VERIFYING"
  | "DELIVERED"
  | "TRIPPED";

export interface StreamReplayEvent {
  seq_id: number;
  run_id: string;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export function subscribeRunStream(
  baseUrl: string,
  runId: string,
  lastSeqId: number,
  onEvent: (ev: StreamReplayEvent) => void,
  onError?: (err: Event) => void,
): () => void {
  const cleanBase = baseUrl.replace(/\/+$/, "");
  const url = `${cleanBase}/api/v1/runs/${encodeURIComponent(runId)}/stream?after_seq=${encodeURIComponent(String(lastSeqId))}`;
  const source = new EventSource(url);
  source.onmessage = (msg) => {
    try {
      const parsed = JSON.parse(msg.data) as StreamReplayEvent;
      onEvent(parsed);
    } catch {
      // Ignore malformed heartbeat frames while keeping stream alive.
    }
  };
  if (onError) {
    source.onerror = onError;
  }
  return () => {
    source.close();
  };
}
