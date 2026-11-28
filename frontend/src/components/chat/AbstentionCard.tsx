"use client";

import { ShieldAlert } from "lucide-react";

export function AbstentionCard({ message }: { message?: string | null }) {
  return (
    <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 flex items-start gap-3">
      <ShieldAlert className="w-4 h-4 text-[var(--text-muted)] mt-0.5 shrink-0" />
      <div className="space-y-1">
        <div className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          Insufficient Authorized Evidence
        </div>
        <p className="text-sm text-[var(--text-primary)]">
          {message ||
            "No authorized sources contained sufficient evidence to answer this question."}
        </p>
      </div>
    </div>
  );
}
