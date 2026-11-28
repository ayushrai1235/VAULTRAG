"use client";

import { AlertTriangle, CheckCircle2, XCircle } from "lucide-react";
import type { ClaimStatus, VerifiedCitation, VerifiedClaim } from "@/lib/types";
import { CitationPill } from "./CitationPill";
import { SafeMarkdown } from "./SafeMarkdown";

function StatusBadge({ status }: { status: ClaimStatus }) {
  if (status === "verified") {
    return (
      <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--status-verified)]">
        <CheckCircle2 className="w-3 h-3" />
        <span>Verified</span>
      </span>
    );
  }
  if (status === "partially_supported" || status === "conflicting_evidence") {
    return (
      <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--status-warning)]">
        <AlertTriangle className="w-3 h-3" />
        <span>
          {status === "conflicting_evidence" ? "Conflicting Evidence" : "Partially Supported"}
        </span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--status-error)]">
      <XCircle className="w-3 h-3" />
      <span>{status.replace("_", " ")}</span>
    </span>
  );
}

export function ClaimBlock({
  claim,
  selectedChunkId,
  onSelectCitation,
}: {
  claim: VerifiedClaim;
  selectedChunkId?: string | null;
  onSelectCitation: (citation: VerifiedCitation, status: ClaimStatus, el: HTMLElement) => void;
}) {
  return (
    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 space-y-2.5">
      <div className="flex items-center justify-between gap-2">
        <StatusBadge status={claim.status} />
        {claim.verifier_score !== null && (
          <span className="text-[11px] font-mono-anchor text-[var(--text-muted)]">
            support: {(claim.verifier_score * 100).toFixed(0)}%
          </span>
        )}
      </div>

      <SafeMarkdown content={claim.text} />

      {claim.citations.length > 0 && (
        <div className="flex flex-wrap gap-1.5 pt-1">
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
      )}
    </div>
  );
}
