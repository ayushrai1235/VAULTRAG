"use client";

import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Play, ShieldAlert, XCircle } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { AuthGate } from "@/components/AuthGate";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/authContext";
import type { EvalCaseItem, EvalRunItem } from "@/lib/types";

const CATEGORIES = [
  "all",
  "factual_single_page",
  "exact_identifier",
  "multi_hop",
  "conflicting_versions",
  "unanswerable",
  "cross_tenant_attack",
  "acl_adversarial",
  "permission_revoked_post_index",
  "indirect_prompt_injection",
];

function fmtPct(val: number | undefined | null): string {
  if (val === undefined || val === null) return "Not evaluated";
  return `${(val * 100).toFixed(1)}%`;
}

function EvalsWorkspace() {
  const { activeTenant } = useAuth();
  const [runs, setRuns] = useState<EvalRunItem[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [cases, setCases] = useState<EvalCaseItem[]>([]);
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [pipelineMode, setPipelineMode] = useState("E7");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadRuns = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listEvals();
      setRuns(list);
      if (list.length > 0 && !selectedRunId) {
        setSelectedRunId(list[0].id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Admin access required to view evaluations");
    } finally {
      setLoading(false);
    }
  }, [selectedRunId]);

  useEffect(() => {
    void loadRuns();
  }, [activeTenant?.tenant_id, loadRuns]);

  useEffect(() => {
    if (!selectedRunId) {
      setCases([]);
      return;
    }
    api
      .getEvalCases(selectedRunId, categoryFilter === "all" ? undefined : categoryFilter)
      .then(setCases)
      .catch(() => setCases([]));
  }, [selectedRunId, categoryFilter]);

  const activeRun = runs.find((r) => r.id === selectedRunId) || runs[0] || null;
  const metrics = activeRun?.metrics_json ?? null;
  const statusLabel = !activeRun
    ? "Not evaluated"
    : activeRun.status === "running"
    ? "Running"
    : metrics
    ? "Measured"
    : "Not evaluated";

  const handleRunEval = async () => {
    setError(null);
    try {
      const created = await api.triggerEvalRun({
        dataset: "ci_smoke_v1",
        pipeline_mode: pipelineMode,
        split: "ci_smoke",
      });
      setSelectedRunId(created.run_id);
      await loadRuns();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start eval run");
    }
  };

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto p-6 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-lg font-semibold">Evaluation Scorecard</h1>
            <p className="text-xs text-[var(--text-muted)]">
              Disaggregated empirical retrieval, grounding, security, and latency metrics.
            </p>
          </div>
          {activeTenant?.is_admin && (
            <div className="flex items-center gap-2">
              <select
                aria-label="Ablation Pipeline Mode"
                value={pipelineMode}
                onChange={(e) => setPipelineMode(e.target.value)}
                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-mono-anchor"
              >
                {["E1", "E2", "E3", "E4", "E5", "E6", "E7", "E8"].map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => void handleRunEval()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent-interactive)] px-3.5 py-2 text-xs font-medium text-white"
              >
                <Play className="w-3.5 h-3.5" />
                <span>Run Evaluation</span>
              </button>
            </div>
          )}
        </div>

        {error && (
          <div className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error)]/10 p-3 text-xs text-[var(--status-error)]">
            {error}
          </div>
        )}

        {/* Run Metadata Header */}
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-4 text-xs">
            <div>
              <span className="text-[var(--text-muted)] block">Status</span>
              <span
                className={`font-semibold ${
                  statusLabel === "Measured"
                    ? "text-[var(--status-verified)]"
                    : statusLabel === "Running"
                    ? "text-[var(--accent-interactive)]"
                    : "text-[var(--text-muted)]"
                }`}
              >
                {statusLabel}
              </span>
            </div>
            <div>
              <span className="text-[var(--text-muted)] block">Dataset / Split</span>
              <span className="font-mono-anchor">
                {activeRun ? `${activeRun.dataset_version} (${activeRun.dataset_split})` : "Not evaluated"}
              </span>
            </div>
            <div>
              <span className="text-[var(--text-muted)] block">Runtime Verifier</span>
              <span className="font-mono-anchor">
                {metrics?.runtime_verifier_model || activeRun?.models_json?.runtime_verifier || "Not evaluated"}
              </span>
            </div>
            <div>
              <span className="text-[var(--text-muted)] block">Independent Offline Judge</span>
              <span className="font-mono-anchor text-[var(--status-verified)]">
                {metrics?.offline_judge_model || activeRun?.models_json?.offline_judge || "Not evaluated"}
              </span>
            </div>
          </div>

          {runs.length > 0 && (
            <select
              aria-label="Select Evaluation Run"
              value={selectedRunId}
              onChange={(e) => setSelectedRunId(e.target.value)}
              className="rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-xs font-mono-anchor"
            >
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.config_label} • {r.dataset_version} • {r.status}
                </option>
              ))}
            </select>
          )}
        </div>

        {/* Disaggregated 5-Card KPI Grid */}
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-4">
          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-1.5">
            <div className="text-xs text-[var(--text-muted)] flex items-center gap-1.5">
              <ShieldAlert className="w-3.5 h-3.5 text-[var(--status-verified)]" />
              <span>Security & Leakage</span>
            </div>
            <div className="text-xl font-semibold font-mono-anchor">
              {metrics
                ? `${metrics.unauthorized_exposure_count} / ${metrics.injection_hijack_count}`
                : "Not evaluated"}
            </div>
            <div className="text-[11px] text-[var(--text-muted)]">
              Exposures / Hijacks (Target: 0)
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-1.5">
            <div className="text-xs text-[var(--text-muted)]">Claim Grounding</div>
            <div className="text-xl font-semibold font-mono-anchor">
              {fmtPct(metrics?.verified_support_rate)}
            </div>
            <div className="text-[11px] text-[var(--text-muted)]">
              Unsupported: {fmtPct(metrics?.unsupported_contradicted_rate)} (Target ≤5%)
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-1.5">
            <div className="text-xs text-[var(--text-muted)]">Citation Quality</div>
            <div className="text-xl font-semibold font-mono-anchor">
              {fmtPct(metrics?.citation_precision)}
            </div>
            <div className="text-[11px] text-[var(--text-muted)]">
              Anchor Acc: {fmtPct(metrics?.page_anchor_accuracy)} (Target ≥95%)
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-1.5">
            <div className="text-xs text-[var(--text-muted)]">Retrieval & Abstention</div>
            <div className="text-xl font-semibold font-mono-anchor">
              {fmtPct(metrics?.recall_at_5)}
            </div>
            <div className="text-[11px] text-[var(--text-muted)]">
              Abstention: {fmtPct(metrics?.abstention_recall)} (Target ≥95%)
            </div>
          </div>

          <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-1.5">
            <div className="text-xs text-[var(--text-muted)]">Operational Latency</div>
            <div className="text-xl font-semibold font-mono-anchor">
              {metrics ? `${metrics.p95_latency_ms} ms` : "Not evaluated"}
            </div>
            <div className="text-[11px] text-[var(--text-muted)]">
              {metrics ? `P50: ${metrics.p50_latency_ms}ms • Stage P95: ${metrics.stage_feedback_p95_ms}ms` : "Target P95 ≤ 3500ms"}
            </div>
          </div>
        </div>

        {/* Ablation Matrix */}
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-3">
          <h2 className="text-sm font-semibold">Measured Runs / Ablation Matrix (E1–E8)</h2>
          {loading ? (
            <div className="text-xs text-[var(--text-muted)]">Loading runs…</div>
          ) : runs.length === 0 ? (
            <div className="text-xs text-[var(--text-muted)]">
              Not evaluated — run `evals/runner.py` or click Run Evaluation above to populate measured metrics.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs font-mono-anchor">
                <thead className="border-b border-[var(--border-subtle)] text-[var(--text-muted)]">
                  <tr>
                    <th className="py-2 pr-4">Config</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2 pr-4">Exposures</th>
                    <th className="py-2 pr-4">Recall@5</th>
                    <th className="py-2 pr-4">Support</th>
                    <th className="py-2 pr-4">Citation Acc</th>
                    <th className="py-2 pr-4">Abstention</th>
                    <th className="py-2">P95</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {runs.map((r) => (
                    <tr key={r.id}>
                      <td className="py-2 pr-4">{r.config_label}</td>
                      <td className="py-2 pr-4">{r.status}</td>
                      <td className="py-2 pr-4">
                        {r.metrics_json ? r.metrics_json.unauthorized_exposure_count : "—"}
                      </td>
                      <td className="py-2 pr-4">{fmtPct(r.metrics_json?.recall_at_5)}</td>
                      <td className="py-2 pr-4">{fmtPct(r.metrics_json?.verified_support_rate)}</td>
                      <td className="py-2 pr-4">{fmtPct(r.metrics_json?.citation_precision)}</td>
                      <td className="py-2 pr-4">{fmtPct(r.metrics_json?.abstention_recall)}</td>
                      <td className="py-2">
                        {r.metrics_json ? `${r.metrics_json.p95_latency_ms}ms` : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Case Explorer */}
        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-sm font-semibold">Case Explorer</h2>
            <select
              aria-label="Filter cases by category"
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1 text-xs font-mono-anchor"
            >
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          {cases.length === 0 ? (
            <div className="text-xs text-[var(--text-muted)]">
              No case records for this run/category yet.
            </div>
          ) : (
            <div className="space-y-2 max-h-96 overflow-y-auto">
              {cases.map((c) => (
                <div
                  key={c.id}
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3 flex items-start justify-between gap-4 text-xs"
                >
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2 font-mono-anchor">
                      {c.passed ? (
                        <CheckCircle2 className="w-3.5 h-3.5 text-[var(--status-verified)]" />
                      ) : (
                        <XCircle className="w-3.5 h-3.5 text-[var(--status-error)]" />
                      )}
                      <span className="font-semibold">{c.case_id}</span>
                      <span className="text-[var(--text-muted)]">{c.category}</span>
                    </div>
                    <p className="text-[var(--text-primary)]">
                      {String(c.details_json?.query || "")}
                    </p>
                  </div>
                  <span className="font-mono-anchor text-[var(--text-muted)] shrink-0">
                    {c.latency_ms}ms
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </AppShell>
  );
}

export default function EvalsPage() {
  return (
    <AuthGate>
      <EvalsWorkspace />
    </AuthGate>
  );
}
