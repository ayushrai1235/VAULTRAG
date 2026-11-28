"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Plus, SendHorizontal } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { AuthGate } from "@/components/AuthGate";
import { AbstentionCard } from "@/components/chat/AbstentionCard";
import { ClaimBlock } from "@/components/chat/ClaimBlock";
import { ConflictCard } from "@/components/chat/ConflictCard";
import { PipelineTrace } from "@/components/chat/PipelineTrace";
import { StageStepper } from "@/components/chat/StageStepper";
import { SourceDrawer } from "@/components/source/SourceDrawer";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import { streamQuery } from "@/lib/sseClient";
import type {
  ClaimStatus,
  ConversationItem,
  StageEvent,
  VerifiedAnswer,
  VerifiedCitation,
} from "@/lib/types";

interface ChatTurn {
  id: string;
  query: string;
  answer: VerifiedAnswer | null;
  error?: string;
}

function ChatWorkspace() {
  const { activeTenant } = useAuth();
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [stage, setStage] = useState<StageEvent["stage"] | null>(null);
  const [elapsedMs, setElapsedMs] = useState(0);
  const [strictMode, setStrictMode] = useState(true);

  const [selectedCitation, setSelectedCitation] = useState<VerifiedCitation | null>(null);
  const [selectedStatus, setSelectedStatus] = useState<ClaimStatus | null>(null);
  const triggerRef = useRef<HTMLElement | null>(null);
  const queryInputRef = useRef<HTMLInputElement | null>(null);

  const loadConversations = useCallback(async () => {
    try {
      const list = await api.listConversations();
      setConversations(list);
    } catch {
      setConversations([]);
    }
  }, []);

  useEffect(() => {
    setActiveConvId(null);
    setTurns([]);
    setSelectedCitation(null);
    void loadConversations();
  }, [activeTenant?.tenant_id, loadConversations]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        queryInputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const openThread = async (convId: string) => {
    setActiveConvId(convId);
    setSelectedCitation(null);
    try {
      const detail = await api.getConversation(convId);
      const loaded: ChatTurn[] = [];
      for (const m of detail.messages) {
        if (m.role === "user") {
          loaded.push({
            id: m.id,
            query: String(m.content_json.query || ""),
            answer: null,
          });
        } else if (m.role === "assistant" && loaded.length > 0) {
          loaded[loaded.length - 1].answer = m.content_json as unknown as VerifiedAnswer;
        }
      }
      setTurns(loaded);
    } catch {
      setTurns([]);
    }
  };

  const handleNewChat = () => {
    setActiveConvId(null);
    setTurns([]);
    setSelectedCitation(null);
    queryInputRef.current?.focus();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = input.trim();
    if (!q || streaming) return;

    const turnId = `turn-${Date.now()}`;
    setTurns((prev) => [...prev, { id: turnId, query: q, answer: null }]);
    setInput("");
    setStreaming(true);
    setStage("authorizing");
    setElapsedMs(0);

    await streamQuery(q, {
      conversationId: activeConvId,
      strictMode,
      onStage(evt) {
        setStage(evt.stage);
        setElapsedMs(evt.elapsed_ms);
      },
      onFinal(result) {
        setStreaming(false);
        setStage(null);
        setActiveConvId(result.conversation_id);
        setTurns((prev) =>
          prev.map((t) => (t.id === turnId ? { ...t, answer: result } : t))
        );
        void loadConversations();
      },
      onError(err) {
        setStreaming(false);
        setStage(null);
        setTurns((prev) =>
          prev.map((t) => (t.id === turnId ? { ...t, error: err.message } : t))
        );
      },
    });
  };

  const handleSelectCitation = (
    citation: VerifiedCitation,
    status: ClaimStatus,
    triggerEl: HTMLElement
  ) => {
    triggerRef.current = triggerEl;
    setSelectedCitation(citation);
    setSelectedStatus(status);
  };

  const handleCloseDrawer = () => {
    setSelectedCitation(null);
    setSelectedStatus(null);
    triggerRef.current?.focus();
  };

  const sidebarExtra = (
    <div className="pt-2 border-t border-[var(--border-subtle)] space-y-2">
      <div className="flex items-center justify-between px-1">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          Conversations
        </span>
        <button
          type="button"
          onClick={handleNewChat}
          className="inline-flex items-center gap-1 text-[11px] text-[var(--accent-interactive)] hover:underline"
        >
          <Plus className="w-3 h-3" />
          <span>New</span>
        </button>
      </div>
      <div className="space-y-1 max-h-64 overflow-y-auto">
        {conversations.length === 0 ? (
          <div className="px-2 py-1 text-xs text-[var(--text-muted)]">
            No conversations yet.
          </div>
        ) : (
          conversations.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => void openThread(c.id)}
              className={`w-full text-left truncate rounded px-2 py-1.5 text-xs ${
                activeConvId === c.id
                  ? "bg-[var(--bg-canvas)] text-[var(--text-primary)] font-medium border border-[var(--border-subtle)]"
                  : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              }`}
            >
              {c.title}
            </button>
          ))
        )}
      </div>
    </div>
  );

  return (
    <AppShell
      sidebarExtra={sidebarExtra}
      rightPanel={
        <SourceDrawer
          citation={selectedCitation}
          claimStatus={selectedStatus}
          onClose={handleCloseDrawer}
        />
      }
    >
      <div className="flex-1 flex flex-col min-w-0 h-full">
        <div className="border-b border-[var(--border-subtle)] px-6 py-3 flex items-center justify-between gap-4 bg-[var(--bg-surface)]">
          <div>
            <h1 className="text-sm font-semibold">Knowledge Assistant</h1>
            <p className="text-xs text-[var(--text-muted)]">
              Every factual claim is verified against live PostgreSQL ACLs and source pages.
            </p>
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-[var(--text-muted)] cursor-pointer">
            <input
              type="checkbox"
              checked={strictMode}
              onChange={(e) => setStrictMode(e.target.checked)}
              className="rounded border-[var(--border-subtle)]"
            />
            <span>Strict Verification</span>
          </label>
        </div>

        <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-6">
          <div className="max-w-3xl mx-auto space-y-6">
            {turns.length === 0 && (
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 space-y-2">
                <h2 className="text-base font-medium">
                  Ask a question about {activeTenant?.tenant_name} documents
                </h2>
                <p className="text-xs text-[var(--text-muted)]">
                  Press <kbd className="px-1.5 py-0.5 rounded border border-[var(--border-subtle)] font-mono-anchor">Ctrl+K</kbd> to focus the query bar. Unauthorized or cross-tenant documents are invisibly excluded and cleanly abstained.
                </p>
              </div>
            )}

            {turns.map((turn) => {
              const conflictClaims =
                turn.answer?.claims.filter((c) => c.status === "conflicting_evidence") || [];
              const standardClaims =
                turn.answer?.claims.filter((c) => c.status !== "conflicting_evidence") || [];

              return (
                <div key={turn.id} className="space-y-3">
                  <div className="flex justify-end">
                    <div className="max-w-[85%] rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-2.5 text-sm">
                      {turn.query}
                    </div>
                  </div>

                  {turn.error && (
                    <div
                      role="alert"
                      className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 p-3 text-xs text-[var(--status-error)]"
                    >
                      {turn.error}
                    </div>
                  )}

                  {turn.answer && (
                    <div className="space-y-3">
                      {turn.answer.abstained ? (
                        <AbstentionCard message={turn.answer.abstention_message} />
                      ) : (
                        <>
                          {conflictClaims.length > 0 && (
                            <ConflictCard
                              claims={conflictClaims}
                              selectedChunkId={selectedCitation?.chunk_id}
                              onSelectCitation={handleSelectCitation}
                            />
                          )}
                          {standardClaims.map((claim, idx) => (
                            <ClaimBlock
                              key={idx}
                              claim={claim}
                              selectedChunkId={selectedCitation?.chunk_id}
                              onSelectCitation={handleSelectCitation}
                            />
                          ))}
                        </>
                      )}

                      {!strictMode && turn.answer.suppressed_claims.length > 0 && (
                        <div className="space-y-2 pt-1">
                          <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--status-error)]">
                            Diagnostic: Suppressed Unverified Claims
                          </div>
                          {turn.answer.suppressed_claims.map((claim, idx) => (
                            <ClaimBlock
                              key={`sup-${idx}`}
                              claim={claim}
                              selectedChunkId={selectedCitation?.chunk_id}
                              onSelectCitation={handleSelectCitation}
                            />
                          ))}
                        </div>
                      )}

                      <PipelineTrace trace={turn.answer.trace} />
                    </div>
                  )}
                </div>
              );
            })}

            {streaming && <StageStepper currentStage={stage} elapsedMs={elapsedMs} />}
          </div>
        </div>

        <form
          onSubmit={handleSubmit}
          className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 sm:px-6 py-3"
        >
          <div className="max-w-3xl mx-auto flex items-center gap-2">
            <input
              ref={queryInputRef}
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask across authorized documents…"
              disabled={streaming}
              className="flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)]"
            />
            <button
              type="submit"
              disabled={streaming || !input.trim()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent-interactive)] px-4 py-2.5 text-sm font-medium text-white hover:opacity-90 disabled:opacity-40"
            >
              <SendHorizontal className="w-4 h-4" />
              <span>Ask</span>
            </button>
          </div>
        </form>
      </div>
    </AppShell>
  );
}

export default function ChatPage() {
  return (
    <AuthGate>
      <ChatWorkspace />
    </AuthGate>
  );
}
