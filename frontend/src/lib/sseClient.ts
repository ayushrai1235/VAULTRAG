import { fetchEventSource } from "@microsoft/fetch-event-source";
import { API_BASE_URL, getInMemoryToken } from "./api";
import type { StageEvent, VerifiedAnswer } from "./types";

export interface StreamQueryOptions {
  conversationId?: string | null;
  strictMode?: boolean;
  pipelineMode?: string | null;
  signal?: AbortSignal;
  onStage: (stage: StageEvent) => void;
  onFinal: (result: VerifiedAnswer) => void;
  onError: (error: Error) => void;
}

/**
 * Streams query pipeline progress via fetch() + SSE (supports POST body & Bearer token).
 * Never uses native EventSource, which cannot send POST bodies or Authorization headers.
 */
export async function streamQuery(
  query: string,
  options: StreamQueryOptions
): Promise<void> {
  const {
    conversationId,
    strictMode = true,
    pipelineMode,
    signal,
    onStage,
    onFinal,
    onError,
  } = options;

  const token = getInMemoryToken();
  if (!token) {
    onError(new Error("Authentication required."));
    return;
  }

  let receivedTerminal = false;

  await fetchEventSource(`${API_BASE_URL}/chat/query`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      Accept: "text/event-stream",
    },
    credentials: "include",
    body: JSON.stringify({
      query,
      conversation_id: conversationId ?? null,
      strict_mode: strictMode,
      pipeline_mode: pipelineMode ?? null,
    }),
    signal,
    openWhenHidden: true,
    async onopen(response) {
      if (response.ok) return;
      const errBody = await response.json().catch(() => ({}));
      throw new Error(errBody.detail || `Query failed (${response.status})`);
    },
    onmessage(ev) {
      if (ev.event === "stage") {
        onStage(JSON.parse(ev.data) as StageEvent);
      } else if (ev.event === "final") {
        receivedTerminal = true;
        onFinal(JSON.parse(ev.data) as VerifiedAnswer);
      } else if (ev.event === "error") {
        receivedTerminal = true;
        const parsed = JSON.parse(ev.data) as { detail?: string };
        onError(new Error(parsed.detail || "Query execution error"));
      }
    },
    onerror(err) {
      if (!receivedTerminal) {
        onError(err instanceof Error ? err : new Error(String(err)));
      }
      throw err; // Prevent automatic silent infinite retries
    },
  });
}
