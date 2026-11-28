"use client";

import { AlertTriangle, CheckCircle2 } from "lucide-react";
import type { ClaimStatus, VerifiedCitation } from "@/lib/types";

export function CitationPill({
  citation,
  claimStatus,
  selected,
  onSelect,
}: {
  citation: VerifiedCitation;
  claimStatus: ClaimStatus;
  selected?: boolean;
  onSelect: (citation: VerifiedCitation, claimStatus: ClaimStatus, triggerEl: HTMLElement) => void;
}) {
  const anchorLabel =
    citation.anchor_type === "page" && citation.page_number !== null
      ? `p.${citation.page_number}`
      : citation.section_heading || "#sec";

  const isWarning =
    claimStatus === "conflicting_evidence" || claimStatus === "partially_supported";

  return (
    <button
      type="button"
      onClick={(e) => onSelect(citation, claimStatus, e.currentTarget)}
      className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-mono-anchor border transition-colors focus:outline-none focus:ring-2 focus:ring-[var(--accent-interactive)] ${
        selected
          ? "border-[var(--accent-interactive)] bg-[var(--accent-interactive)]/20 text-[var(--text-primary)]"
          : "border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-[var(--text-muted)] hover:border-[var(--accent-interactive)] hover:text-[var(--text-primary)]"
      }`}
    >
      {isWarning ? (
        <AlertTriangle className="w-3 h-3 text-[var(--status-warning)]" />
      ) : (
        <CheckCircle2 className="w-3 h-3 text-[var(--status-verified)]" />
      )}
      <span>
        {citation.doc_title} • {anchorLabel}
      </span>
    </button>
  );
}
