"use client";

import { AlertTriangle } from "lucide-react";
import type { ClaimStatus, VerifiedCitation, VerifiedClaim } from "@/lib/types";
import { CitationPill } from "./CitationPill";
import { SafeMarkdown } from "./SafeMarkdown";

export function ConflictCard({
  claims,
  selectedChunkId,
  onSelectCitation,
}: {
  claims: VerifiedClaim[];
  selectedChunkId?: string | null;
  onSelectCitation: (citation: VerifiedCitation, status: ClaimStatus, el: HTMLElement) => void;
}) {
  return (
    <div className="rounded-lg border border-[var(--status-warning)]/60 bg-[var(--status-warning)]/10 p-4 space-y-3">
      <div className="flex items-center gap-2 text-xs font-semibold text-[var(--status-warning)]">
        <AlertTriangle className="w-4 h-4" />
        <span>Conflicting Authorized Sources Detected</span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {claims.map((claim, idx) => (
          <div
            key={idx}
            className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 space-y-2"
          >
            <div className="text-[11px] font-mono-anchor text-[var(--text-muted)]">
              Position {idx + 1}
              {claim.citations[0]
                ? ` • ${claim.citations[0].doc_title} v${claim.citations[0].document_version}`
                : ""}
            </div>
            <SafeMarkdown content={claim.text} />
            <div className="flex flex-wrap gap-1.5">
              {claim.citations.map((cit) => (
                <CitationPill
                  key={`${cit.chunk_id}-${cit.source_id}`}
                  citation={cit}
                  claimStatus={claim.status}
                  selected={selectedChunkId === cit.chunk_id}
                  onSelect={onSelectCitation}
                />
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
