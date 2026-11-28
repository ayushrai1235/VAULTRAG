"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FileWarning,
  X,
} from "lucide-react";
import { ApiError, api } from "@/lib/api";
import type {
  ClaimStatus,
  DocumentPageResponse,
  VerifiedCitation,
} from "@/lib/types";

export function SourceDrawer({
  citation,
  claimStatus,
  onClose,
}: {
  citation: VerifiedCitation | null;
  claimStatus: ClaimStatus | null;
  onClose: () => void;
}) {
  const [pageData, setPageData] = useState<DocumentPageResponse | null>(null);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [unavailable, setUnavailable] = useState(false);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!citation) return;
    const targetPage = citation.page_number ?? 1;
    setCurrentPage(targetPage);
    setUnavailable(false);
    setLoading(true);
    api
      .getDocumentPage(citation.doc_id, targetPage)
      .then((res) => {
        setPageData(res);
        setUnavailable(false);
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 404) {
          setUnavailable(true);
          setPageData(null);
        } else {
          setUnavailable(true);
        }
      })
      .finally(() => setLoading(false));
  }, [citation]);

  useEffect(() => {
    if (!citation) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [citation, onClose]);

  if (!citation) return null;

  const navigatePage = async (nextPage: number) => {
    if (nextPage < 1) return;
    setLoading(true);
    try {
      const res = await api.getDocumentPage(citation.doc_id, nextPage);
      setPageData(res);
      setCurrentPage(nextPage);
      setUnavailable(false);
    } catch {
      setUnavailable(true);
      setPageData(null);
    } finally {
      setLoading(false);
    }
  };

  const isWarning =
    claimStatus === "conflicting_evidence" || claimStatus === "partially_supported";

  return (
    <aside
      aria-label="Source Inspector"
      className="fixed inset-y-0 right-0 z-40 w-full sm:w-[400px] lg:static lg:z-auto border-l border-[var(--border-subtle)] bg-[var(--bg-surface)] flex flex-col shrink-0"
    >
      <div className="p-4 border-b border-[var(--border-subtle)] flex items-start justify-between gap-2">
        <div className="space-y-1 min-w-0">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold truncate">{citation.doc_title}</h2>
            <span className="text-[11px] font-mono-anchor px-1.5 py-0.5 rounded border border-[var(--border-subtle)] text-[var(--text-muted)]">
              v{pageData?.document_version ?? citation.document_version}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-mono-anchor text-[var(--text-muted)]">
              {citation.anchor_type === "page"
                ? `Page ${currentPage}${pageData?.total_pages ? ` of ${pageData.total_pages}` : ""}`
                : `Section: ${citation.section_heading ?? "#document"}`}
            </span>
            {isWarning ? (
              <span className="inline-flex items-center gap-1 text-[var(--status-warning)]">
                <AlertTriangle className="w-3 h-3" />
                <span>Conflicting</span>
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 text-[var(--status-verified)]">
                <CheckCircle2 className="w-3 h-3" />
                <span>Verified</span>
              </span>
            )}
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close Source Inspector"
          className="p-1.5 rounded border border-[var(--border-subtle)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      <div className="p-4 flex-1 overflow-y-auto space-y-4">
        <div className="rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-[11px] font-mono-anchor text-[var(--text-muted)]">
          Diagnostic Relevance Score (non-probabilistic):{" "}
          <span className="text-[var(--text-primary)]">
            {citation.rerank_score.toFixed(4)}
          </span>
        </div>

        {loading && (
          <div className="text-xs text-[var(--text-muted)]">
            Verifying live document ACLs…
          </div>
        )}

        {unavailable && !loading && (
          <div className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 p-4 flex items-start gap-3">
            <FileWarning className="w-4 h-4 text-[var(--status-error)] shrink-0 mt-0.5" />
            <p className="text-xs text-[var(--text-primary)]">
              Source unavailable — this document is no longer accessible or has been removed.
            </p>
          </div>
        )}

        {!unavailable && pageData && (
          <div className="space-y-3">
            {pageData.chunks.map((ch) => {
              const highlighted = ch.chunk_id === citation.chunk_id;
              return (
                <div
                  key={ch.chunk_id}
                  className={`rounded-lg border p-3 text-xs leading-relaxed whitespace-pre-wrap ${
                    highlighted
                      ? "border-[var(--accent-interactive)] bg-[var(--accent-interactive)]/10"
                      : "border-[var(--border-subtle)] bg-[var(--bg-canvas)]"
                  }`}
                >
                  {ch.raw_text}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {citation.anchor_type === "page" && !unavailable && (
        <div className="p-3 border-t border-[var(--border-subtle)] flex items-center justify-between">
          <button
            type="button"
            disabled={loading || currentPage <= 1}
            onClick={() => void navigatePage(currentPage - 1)}
            className="inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] px-2.5 py-1 text-xs disabled:opacity-40"
          >
            <ChevronLeft className="w-3.5 h-3.5" />
            <span>Prev Page</span>
          </button>
          <button
            type="button"
            disabled={
              loading ||
              (pageData?.total_pages != null && currentPage >= pageData.total_pages)
            }
            onClick={() => void navigatePage(currentPage + 1)}
            className="inline-flex items-center gap-1 rounded border border-[var(--border-subtle)] px-2.5 py-1 text-xs disabled:opacity-40"
          >
            <span>Next Page</span>
            <ChevronRight className="w-3.5 h-3.5" />
          </button>
        </div>
      )}
    </aside>
  );
}
