"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { AuthGate } from "@/components/AuthGate";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import type { JobItem } from "@/lib/types";

function JobsWorkspace() {
  const { activeTenant } = useAuth();
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadJobs = useCallback(async () => {
    setError(null);
    try {
      const res = await api.listJobs();
      setJobs(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Admin access required to view jobs");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadJobs();
  }, [activeTenant?.tenant_id, loadJobs]);

  useEffect(() => {
    const hasActive = jobs.some((j) => j.status === "queued" || j.status === "running");
    if (!hasActive) return;
    const timer = setInterval(() => void loadJobs(), 5000);
    return () => clearInterval(timer);
  }, [jobs, loadJobs]);

  const handleRetry = async (jobId: string) => {
    await api.retryJob(jobId);
    await loadJobs();
  };

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto p-6 space-y-5">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold">Jobs & Reconciliation Activity</h1>
            <p className="text-xs text-[var(--text-muted)]">
              Background ingestion, reindexing, deletion, and reconciliation queue.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadJobs()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Refresh</span>
          </button>
        </div>

        {error && (
          <div className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 p-3 text-xs text-[var(--status-error)]">
            {error}
          </div>
        )}

        {loading ? (
          <div className="text-xs text-[var(--text-muted)]">Loading jobs…</div>
        ) : jobs.length === 0 ? (
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-xs text-[var(--text-muted)]">
            No jobs recorded for this tenant.
          </div>
        ) : (
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] overflow-x-auto">
            <table className="w-full text-left text-xs font-mono-anchor">
              <thead className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                <tr>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Document ID</th>
                  <th className="px-4 py-3">Stage</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Attempts</th>
                  <th className="px-4 py-3">Error</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-subtle)]">
                {jobs.map((j) => (
                  <tr key={j.id}>
                    <td className="px-4 py-3">{j.job_type} (v{j.target_version})</td>
                    <td className="px-4 py-3">{j.document_id.slice(0, 8)}…</td>
                    <td className="px-4 py-3">{j.stage}</td>
                    <td className="px-4 py-3">{j.status}</td>
                    <td className="px-4 py-3">{j.attempts}</td>
                    <td className="px-4 py-3 text-[var(--status-error)]">
                      {j.error_code ? `${j.error_code}: ${j.error_detail || ""}` : "—"}
                    </td>
                    <td className="px-4 py-3 text-right">
                      {activeTenant?.is_admin && j.status === "failed" && (
                        <button
                          type="button"
                          onClick={() => void handleRetry(j.id)}
                          className="rounded border border-[var(--border-subtle)] px-2 py-1 hover:border-[var(--accent-interactive)]"
                        >
                          Retry
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </AppShell>
  );
}

export default function JobsPage() {
  return (
    <AuthGate>
      <JobsWorkspace />
    </AuthGate>
  );
}
