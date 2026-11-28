"use client";

import { Check, Loader2 } from "lucide-react";
import type { StageEvent } from "@/lib/types";

const STAGES: Array<{ key: StageEvent["stage"]; label: string }> = [
  { key: "authorizing", label: "Authorizing" },
  { key: "retrieving", label: "Searching" },
  { key: "reranking", label: "Reranking" },
  { key: "verifying", label: "Verifying" },
];

export function StageStepper({
  currentStage,
  elapsedMs,
}: {
  currentStage: StageEvent["stage"] | null;
  elapsedMs: number;
}) {
  if (!currentStage) return null;
  const activeIdx = STAGES.findIndex((s) => s.key === currentStage);

  return (
    <div
      aria-live="polite"
      className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 flex flex-wrap items-center justify-between gap-3"
    >
      <div className="flex flex-wrap items-center gap-3">
        {STAGES.map((st, idx) => {
          const done = idx < activeIdx;
          const active = idx === activeIdx;
          return (
            <div key={st.key} className="flex items-center gap-1.5 text-xs">
              {done ? (
                <Check className="w-3.5 h-3.5 text-[var(--status-verified)]" />
              ) : active ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin text-[var(--accent-interactive)]" />
              ) : (
                <span className="w-2 h-2 rounded-full bg-[var(--border-subtle)] inline-block" />
              )}
              <span
                className={
                  active
                    ? "text-[var(--text-primary)] font-medium"
                    : done
                    ? "text-[var(--status-verified)]"
                    : "text-[var(--text-muted)]"
                }
              >
                {st.label}
              </span>
              {idx < STAGES.length - 1 && (
                <span className="text-[var(--border-subtle)] ml-1">→</span>
              )}
            </div>
          );
        })}
      </div>
      <span className="text-xs font-mono-anchor text-[var(--text-muted)]">
        {elapsedMs} ms
      </span>
    </div>
  );
}
