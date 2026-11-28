"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { PipelineTrace as TraceType } from "@/lib/types";

export function PipelineTrace({ trace }: { trace: TraceType }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="pt-1">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-1 text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)] font-mono-anchor"
      >
        {open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
        <span>Inspect Pipeline ({trace.total_ms} ms)</span>
      </button>

      {open && (
        <div className="mt-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 text-xs font-mono-anchor space-y-2">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <div>
              <span className="text-[var(--text-muted)] block">Mode</span>
              <span>{trace.pipeline_mode} ({trace.verification_mode})</span>
            </div>
            <div>
              <span className="text-[var(--text-muted)] block">Candidates</span>
              <span>{trace.pre_filtered_candidates} → {trace.reranked_count}</span>
            </div>
            <div>
              <span className="text-[var(--text-muted)] block">Authz / Rewrite</span>
              <span>{trace.authz_ms}ms / {trace.rewrite_ms}ms</span>
            </div>
            <div>
              <span className="text-[var(--text-muted)] block">Search / Rerank</span>
              <span>{trace.retrieval_ms}ms / {trace.rerank_ms}ms</span>
            </div>
            <div>
              <span className="text-[var(--text-muted)] block">Generate / Verify</span>
              <span>{trace.generate_ms}ms / {trace.verify_ms}ms</span>
            </div>
            <div>
              <span className="text-[var(--text-muted)] block">Total</span>
              <span>{trace.total_ms}ms</span>
            </div>
          </div>
          {trace.rewritten_query && (
            <div className="border-t border-[var(--border-subtle)] pt-2">
              <span className="text-[var(--text-muted)]">Rewritten Query: </span>
              <span>{trace.rewritten_query}</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
