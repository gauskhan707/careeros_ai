import React, { useState } from "react";
import { Globe, Play, PlusCircle, AlertTriangle } from "lucide-react";
import { api } from "../api";
import { safeHref } from "../utils/safeHref";
import { ConfirmDialog } from "./ConfirmDialog";
import { IndiaJobShortlist } from "./IndiaJobShortlist";

interface Props {
  jobsOnly?: boolean;
  sources: Array<Record<string, unknown>>;
  onDiscoveryCompleted: () => Promise<void>;
}

export const DiscoverySources: React.FC<Props> = ({
  jobsOnly = false,
  sources,
  onDiscoveryCompleted,
}) => {
  const [running, setRunning] = useState(false);
  const [workflowScope, setWorkflowScope] = useState<
    "all" | "india" | "remote_worldwide" | "international"
  >("all");
  const [lastRun, setLastRun] = useState<Record<string, unknown> | null>(null);
  const [recentRuns, setRecentRuns] = useState<Array<Record<string, unknown>>>([]);
  const [planPreview, setPlanPreview] = useState<Awaited<ReturnType<typeof api.previewDiscoveryPlan>> | null>(null);
  const [planFailed, setPlanFailed] = useState(false);
  const budgets = planPreview?.current_budget;
  const [inventory, setInventory] = useState<Array<Record<string, unknown>>>([]);
  const [sourceFilter, setSourceFilter] = useState("");
  const [showAllSources, setShowAllSources] = useState(false);
  const visibleSources = sources.filter((source) =>
    [source.name, source.access_method, source.status, source.adapter_key]
      .some((s) => String(s ?? "").toLowerCase().includes(sourceFilter.trim().toLowerCase())),
  );
  const displayedSources =
    sourceFilter.trim() || showAllSources ? visibleSources : visibleSources.slice(0, 10);
  const [inspectUrl, setInspectUrl] = useState("");
  const [inspectEmployer, setInspectEmployer] = useState("");
  const [inspectTitle, setInspectTitle] = useState("");
  const [inspectLoc, setInspectLoc] = useState("");
  const [inspectJd, setInspectJd] = useState("");
  const [inspectMsg, setInspectMsg] = useState("");
  const [error, setError] = useState("");
  const [sourceApprovalConfirm, setSourceApprovalConfirm] = useState<{
    sourceId: number;
    approvalId: number;
    name: string;
    accessMethod: string;
  } | null>(null);

  React.useEffect(() => {
    void api
      .listDiscoveryRuns()
      .then(setRecentRuns)
      .catch(() => {});
    void api
      .listSourceInventory()
      .then((res) => setInventory(res.items || []))
      .catch(() => {});
  }, [sources.length, lastRun]);

  React.useEffect(() => {
    let current = true;
    setPlanPreview(null);
    setPlanFailed(false);
    void api.previewDiscoveryPlan(workflowScope)
      .then((plan) => { if (current) setPlanPreview(plan); })
      .catch(() => { if (current) setPlanFailed(true); });
    return () => { current = false; };
  }, [workflowScope, sources, lastRun]);

  const handleRunLive = async () => {
    setRunning(true);
    setError("");
    setInspectMsg("");
    setLastRun(null);
    const previousId = Number(recentRuns[0]?.id ?? 0);
    try {
      const res = await api.runDiscovery(undefined, 10, workflowScope);
      setLastRun(res);
      if (res.status === "busy") setInspectMsg("A search is already running. Open Recent Searches for progress.");
      if (res.status === "disabled") {
        setInspectMsg(String(res.summary?.reason || "Selected workflow is currently disabled."));
      }
      await onDiscoveryCompleted();
    } catch (err) {
      // A connection can end after commit. Read the ledger before suggesting a retry.
      const history = await api.listDiscoveryRuns().catch(() => []);
      const latest = history[0];
      if (latest && Number(latest.id) > previousId && latest.workflow_scope === workflowScope) {
        setRecentRuns(history);
        setLastRun(latest);
        setError("The search response was interrupted. Check the saved run below before retrying.");
        await onDiscoveryCompleted().catch(() => {});
      } else {
        setError(err instanceof Error ? err.message : "Discovery run failed");
      }
    } finally {
      setRunning(false);
    }
  };

  const handleInspectUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setInspectMsg("");
    try {
      const res = await api.inspectUrl({
        url: inspectUrl,
        title_override: inspectTitle,
        employer_override: inspectEmployer,
        location_override: inspectLoc,
        manual_description: inspectJd,
      });
      if (res.ok) {
        setInspectMsg(
          `Imported job #${String(res.job_id)} (${String(res.canonical_title)}) — status: ${String(res.verification_status)}`,
        );
        setInspectUrl("");
        setInspectTitle("");
        setInspectEmployer("");
        setInspectLoc("");
        setInspectJd("");
        await onDiscoveryCompleted();
      } else {
        setError(
          String(
            res.error ||
              "Could not inspect URL; paste job description manually below.",
          ),
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "URL inspection failed");
    }
  };

  const summary = (lastRun?.summary as Record<string, unknown>) || null;
  const failures =
    (summary?.partial_failures as Array<Record<string, string>>) || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
      {error && (
        <div className="banner banner-error" role="alert">
          <span>{error}</span>
        </div>
      )}
      {inspectMsg && (
        <div className="banner banner-info" role="status">
          <span>{inspectMsg}</span>
        </div>
      )}

      <section className="card">
        <div className="card-header">
          <div>
            <h2 className="card-title">Find Jobs From Public Boards</h2>
            <p
              style={{
                margin: "4px 0 0",
                color: "var(--text-muted)",
                fontSize: "0.86rem",
              }}
            >
              Queries approved free job boards and company career pages. Any budget limits or
              partial errors are shown clearly below.
            </p>
          </div>
          <div style={{ display: "flex", gap: "8px", alignItems: "flex-end", flexWrap: "wrap" }}>
            <label htmlFor="workflow-scope" className="field" style={{ minWidth: "200px" }}>
              Which Jobs to Search
              <select
                id="workflow-scope"
                disabled={running}
                value={workflowScope}
                onChange={(e) =>
                  setWorkflowScope(
                    e.target.value as "all" | "india" | "remote_worldwide" | "international",
                  )
                }
              >
                <option value="all">India &amp; Global Remote (Default)</option>
                <option value="india">India Jobs Only</option>
                <option value="remote_worldwide">Global Remote Only</option>
                <option value="international">Relocation Abroad (Off by Default)</option>
              </select>
            </label>
            <button
              type="button"
              className="btn btn-primary"
              onClick={handleRunLive}
              disabled={running || !planPreview?.workflow_enabled || !planPreview.active_sources_planned.length}
            >
              <Play size={16} />
              {running ? "Searching..." : "Find New Jobs Now"}
            </button>
          </div>
        </div>
        <section className="search-targets" aria-live="polite" aria-label="Upcoming search">
          {planFailed ? (
            <div role="alert">Search preview unavailable. Refresh to retry.</div>
          ) : !planPreview ? (
            <span>Checking available sources…</span>
          ) : !planPreview.workflow_enabled ? (
            <strong>International discovery is off. No requests will be made.</strong>
          ) : (
            <>
              <div className="target-heading">
                <strong>{planPreview.active_sources_planned.length} sources ready</strong>
                <span className="badge badge-live">Free public search · $0</span>
              </div>
              <p>
                {planPreview.city_mode === "local_priority"
                  ? `Local priority for this batch · ${planPreview.selected_cities.join(" · ")}`
                  : planPreview.city_mode === "all_paused"
                    ? "All saved local cities are paused. Unpause a city in Career Profile or keep remote feeds active."
                    : planPreview.city_mode === "remote"
                      ? "Worldwide remote search runs independently of your city choices."
                      : "All available cities. Choose priorities in Career Profile."}
                {planPreview.yield_weighted ? " · Yield-weighted rotation active" : ""}
              </p>
              {Array.isArray(planPreview.paused_cities) && planPreview.paused_cities.length > 0 && (
                <p style={{ fontSize: "0.82rem", color: "var(--text-muted)" }}>
                  Paused cities · {planPreview.paused_cities.join(" · ")}
                </p>
              )}
              {planPreview.city_mode === "local_priority" && planPreview.next_batch_cities.length > 0 && (
                <p>Next batch · {planPreview.next_batch_cities.join(" · ")}</p>
              )}
              <details>
                <summary>About {planPreview.estimated_free_api_calls} initial requests · {planPreview.skipped_sources.length} skipped sources</summary>
                <p>{planPreview.active_sources_planned.join(", ")}</p>
                <p>Job detail requests and retries count toward your daily limit. Paid searches require separate approval.</p>
                {planPreview.skipped_sources.map((s) => (
                  <div key={s.adapter_key}>{s.adapter_key} · {s.reason.replaceAll("_", " ")}</div>
                ))}
              </details>
            </>
          )}
        </section>
        {budgets && (
          <details style={{ marginBottom: "10px", fontSize: "0.84rem" }}>
            <summary>
              Daily Search Quota: {String(budgets.daily_requests_used ?? 0)} /{" "}
              {String(budgets.daily_request_limit ?? 100)} free checks used · $
              {String(budgets.monthly_usd_spent ?? 0)} spent
            </summary>
            <div
              style={{
                marginTop: "8px",
                padding: "8px 12px",
                background: "var(--surface-muted)",
                borderRadius: "8px",
                display: "flex",
                gap: "14px",
                flexWrap: "wrap",
              }}
            >
              {Array.isArray(budgets.providers) &&
                budgets.providers.map((p: Record<string, unknown>) => (
                  <span key={String(p.scope)}>
                    <strong>{String(p.scope).replace("provider:", "").replaceAll("_", " ")}:</strong>{" "}
                    {String(p.used_calls ?? 0)}/{String(p.limit_calls ?? 0)}{" "}
                    {String(p.currency ?? "")}
                  </span>
                ))}
            </div>
          </details>
        )}

        <button
          className="btn"
          onClick={async () => {
            try {
              const run = (await api.listDiscoveryRuns()).find(
                (r) => r.status === "running",
              );
              if (run) {
                await api.cancelRun(Number(run.id));
                setInspectMsg(
                  "Cancellation requested. The current provider may finish first.",
                );
              } else setInspectMsg("No running search found.");
            } catch (e) {
              setError(String(e));
            }
          }}
        >
          Stop active search
        </button>
        {summary && (
          <div
            style={{
              marginTop: "12px",
              padding: "12px",
              background: "var(--surface-muted)",
              borderRadius: "10px",
            }}
          >
            <div
              style={{
                display: "flex",
                gap: "16px",
                flexWrap: "wrap",
                fontSize: "0.9rem",
              }}
            >
              <span>
                <strong>Status:</strong> {String(lastRun?.status).replaceAll("_", " ")}
              </span>
              <span>
                <strong>Checked:</strong> {String(summary.total_fetched ?? 0)}
              </span>
              <span>
                <strong>New Jobs Saved:</strong>{" "}
                {String(summary.total_new_canonical ?? 0)}
              </span>
              <span>
                <strong>Already Saved:</strong>{" "}
                {String(summary.total_deduped ?? 0)}
              </span>
            </div>
            {failures.length > 0 && (
              <div
                style={{
                  marginTop: "8px",
                  color: "var(--warn)",
                  fontSize: "0.85rem",
                  display: "flex",
                  alignItems: "center",
                  gap: "6px",
                }}
              >
                <AlertTriangle size={15} />
                Partial coverage warnings:{" "}
                {failures.map((f) => `${f.source} (${f.reason})`).join("; ")}
              </div>
            )}
          </div>
        )}
      </section>

      {!jobsOnly && <IndiaJobShortlist onCompleted={onDiscoveryCompleted} />}

      {recentRuns.length > 0 && (
        <section className="card" aria-label="Recent Search Results">
          <h3 className="card-title" style={{ marginBottom: "8px" }}>
            Recent Searches ({recentRuns.length})
          </h3>
          <div style={{ display: "flex", flexDirection: "column", gap: "8px", fontSize: "0.85rem" }}>
            {recentRuns.slice(0, 3).map((run) => {
              const runSummary = (run.summary as Record<string, unknown>) || {};
              const rec = (runSummary.reconciliation as Record<string, unknown>) || null;
              return (
              <div
                key={String(run.id)}
                style={{
                  padding: "10px 12px",
                  background: "var(--surface-muted)",
                  borderRadius: "8px",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "6px" }}>
                  <strong>
                    Search #{String(run.id)} · {String(run.workflow_scope || "all").replaceAll("_", " ")}
                  </strong>
                  <span className="badge badge-neutral" style={{ textTransform: "capitalize" }}>
                    {String(run.status).replaceAll("_", " ")}
                  </span>
                </div>
                {rec && (
                  <div style={{ marginTop: "4px", color: "var(--text-muted)" }}>
                    Checked <strong>{String(rec.raw_fetched ?? 0)}</strong> listings ·{" "}
                    <strong>{String(rec.new_created ?? 0)}</strong> new jobs added ·{" "}
                    <strong>{String(rec.duplicates_merged ?? 0)}</strong> already saved
                    {!jobsOnly && <> · <strong>{String(rec.eligible ?? 0)}</strong> eligible matches</>}
                  </div>
                )}
                {Array.isArray(run.provider_runs) && run.provider_runs.length > 0 && (
                  <details style={{ marginTop: "6px" }}>
                    <summary style={{ fontSize: "0.8rem" }}>View board-by-board log</summary>
                    <ul style={{ margin: "6px 0 0", paddingLeft: "18px", fontSize: "0.8rem" }}>
                      {run.provider_runs.map((pr: Record<string, unknown>) => {
                        const f = (pr.funnel as Record<string, unknown>) || {};
                        return (
                          <li key={String(pr.id)}>
                            <strong>{String(pr.source_key)}</strong> ({String(f.status_label || pr.status).replaceAll("_", " ")}):{" "}
                            checked {String(f.raw_returned ?? pr.items_fetched ?? 0)} · new{" "}
                            {String(f.new_created ?? pr.items_new ?? 0)} · saved{" "}
                            {String(f.duplicates_merged ?? pr.items_deduped ?? 0)} ({String(pr.duration_ms ?? 0)} ms)
                            {f.city_hits && typeof f.city_hits === "object" && Object.keys(f.city_hits).length > 0 ? (
                              <div>Local matches · {Object.entries(f.city_hits).map(([city, count]) => `${city} (${count})`).join(" · ")}</div>
                            ) : null}
                          </li>
                        );
                      })}
                    </ul>
                  </details>
                )}
              </div>
              );
            })}
          </div>
        </section>
      )}
      {inventory.length > 0 && (
        <section className="card" aria-label="Supported Job Platforms and Manual Links">
          <details>
            <summary style={{ cursor: "pointer", fontWeight: 700 }}>
              Supported Job Websites &amp; Manual Links ({inventory.length})
            </summary>
            <div style={{ marginTop: "10px", display: "flex", flexDirection: "column", gap: "6px", fontSize: "0.83rem" }}>
              {inventory.map((item) => (
                <div
                  key={String(item.source_id)}
                  style={{
                    padding: "6px 10px",
                    borderBottom: "1px solid var(--border)",
                    display: "flex",
                    justifyContent: "space-between",
                    gap: "12px",
                    flexWrap: "wrap",
                  }}
                >
                  <div>
                    <strong>{String(item.source_id)} · {String(item.name)}</strong>{" "}
                    <span className="badge badge-neutral">{String(item.access_method)}</span>
                    <div style={{ color: "var(--text-muted)" }}>{String(item.status_reason || "")}</div>
                  </div>
                  {(() => {
                    const safeManualUrl = safeHref(
                      typeof item.manual_search_url === "string"
                        ? item.manual_search_url
                        : "",
                    );
                    if (!item.manual_search_url) return null;
                    return safeManualUrl ? (
                      <a href={safeManualUrl} target="_blank" rel="noopener noreferrer">
                        Open manual / docs link
                      </a>
                    ) : (
                      <span className="badge badge-danger">Unsafe link blocked</span>
                    );
                  })()}
                </div>
              ))}
            </div>
          </details>
        </section>
      )}

      {!jobsOnly && <details className="card">
        <summary style={{ fontSize: "1rem" }}>+ Import a Single Job Link Manually</summary>
        <p style={{ margin: "6px 0 12px", color: "var(--text-muted)", fontSize: "0.85rem" }}>
          Paste any job link or description to check your match score and add it to Jobs.
        </p>
        <form
          onSubmit={handleInspectUrl}
          style={{ display: "flex", flexDirection: "column", gap: "10px" }}
        >
          <div className="grid-3">
            <div className="field">
              <label htmlFor="inspect-url">Job Link (URL)</label>
              <input
                id="inspect-url"
                required
                value={inspectUrl}
                onChange={(e) => setInspectUrl(e.target.value)}
                placeholder="https://..."
              />
            </div>
            <div className="field">
              <label htmlFor="inspect-title">Job Title (optional)</label>
              <input
                id="inspect-title"
                value={inspectTitle}
                onChange={(e) => setInspectTitle(e.target.value)}
                placeholder="Data Scientist"
              />
            </div>
            <div className="field">
              <label htmlFor="inspect-loc">Location (optional)</label>
              <input
                id="inspect-loc"
                value={inspectLoc}
                onChange={(e) => setInspectLoc(e.target.value)}
                placeholder="Mumbai / Remote India"
              />
            </div>
          </div>
          <div className="field">
            <label htmlFor="inspect-employer">
              Company Name (helps match and avoid duplicates)
            </label>
            <input
              id="inspect-employer"
              maxLength={240}
              value={inspectEmployer}
              onChange={(e) => setInspectEmployer(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="inspect-jd">
              Paste job description (helpful if the site blocks automated reading)
            </label>
            <textarea
              id="inspect-jd"
              rows={2}
              value={inspectJd}
              onChange={(e) => setInspectJd(e.target.value)}
            />
          </div>
          <div>
            <button type="submit" className="btn">
              <PlusCircle size={15} /> Check &amp; Add Job
            </button>
          </div>
        </form>
      </details>}

      <section className="card">
        {!jobsOnly && <form
          className="actions"
          style={{ marginBottom: 20 }}
          onSubmit={async (e) => {
            e.preventDefault();
            const form = e.currentTarget;
            setError("");
            try {
              await api.proposeBoard(String(new FormData(form).get("url")));
              form.reset();
              await onDiscoveryCompleted();
              setInspectMsg("Company career board queued for review below.");
            } catch (err) {
              setError(String(err));
            }
          }}
        >
          <label className="field" style={{ flex: "1 1 260px" }}>
            Track a Company Career Page (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday)
            <input
              required
              name="url"
              type="url"
              placeholder="https://jobs.lever.co/company"
            />
          </label>
          <button className="btn">Add for review</button>
        </form>}
        <div className="target-heading" style={{ marginBottom: "12px" }}>
          <h3 className="card-title" aria-live="polite">
            Job Boards Directory ({visibleSources.length} of {sources.length})
          </h3>
          <label className="field">
            Filter sources
            <input type="search" value={sourceFilter} placeholder="Name, access or status"
              onChange={(e) => setSourceFilter(e.target.value)} />
          </label>
        </div>
        {!visibleSources.length && <p role="status">No sources match this filter.</p>}
        <div
          tabIndex={0}
          role="region"
          aria-label="Provider performance and controls"
          style={{ overflowX: "auto" }}
        >
          <table
            className="source-registry"
            style={{
              width: "100%",
              borderCollapse: "collapse",
              fontSize: "0.85rem",
            }}
          >
            <thead>
              <tr
                style={{
                  textAlign: "left",
                  borderBottom: "1px solid var(--border)",
                }}
              >
                <th style={{ padding: "8px" }}>Job Board</th>
                <th style={{ padding: "8px" }}>Method</th>
                <th style={{ padding: "8px" }}>Status</th>
                <th style={{ padding: "8px" }}>Jobs Found</th>
                <th style={{ padding: "8px" }}>Speed</th>
                <th style={{ padding: "8px" }}>Notes</th>
                <th style={{ padding: "8px" }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {displayedSources.map((s) => (
                <tr
                  key={String(s.id)}
                  style={{ borderBottom: "1px solid var(--border)" }}
                >
                  <td style={{ padding: "8px", fontWeight: 600 }}>
                    <span
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                      }}
                    >
                      <Globe size={14} /> {String(s.name)}
                    </span>
                  </td>
                  <td data-label="Access" style={{ padding: "8px" }}>{String(s.access_method).replaceAll("_", " ")}</td>
                  <td data-label="Status" style={{ padding: "8px" }}>
                    <span
                      className={`badge ${s.status === "active" ? "badge-live" : s.status === "quarantined" ? "badge-warn" : "badge-neutral"}`}
                    >
                      {s.status === "active" &&
                      s.access_method === "quarantined"
                        ? "Reviewed only"
                        : String(s.status)}
                    </span>
                  </td>
                  <td data-label="Yield" style={{ padding: "8px" }}>
                    {s.last_successful_run_at || s.yield_count ? String(s.yield_count ?? 0) : "—"}
                  </td>
                  <td data-label="Latency" style={{ padding: "8px" }}>
                    {s.last_successful_run_at
                      ? String(s.avg_latency_ms) + " ms"
                      : "—"}
                  </td>
                  <td
                    className="source-notes"
                    style={{
                      padding: "8px",
                      color: "var(--text-muted)",
                    }}
                  >
                    {String(s.terms_notes || "")}
                    {!!s.last_error && (
                      <p style={{ color: "var(--danger)" }}>
                        {String(s.last_error)}
                      </p>
                    )}
                  </td>
                  <td style={{ padding: "8px" }}>
                    {["active", "disabled"].includes(String(s.status)) &&
                      !s.requires_credentials &&
                      !s.cost_per_call_usd &&
                      [
                        "board",
                        "public_api",
                        "rss",
                        "public_rss",
                        "official_api",
                      ].includes(String(s.access_method)) && (
                        <button
                          className="btn"
                          aria-label={`${s.status === "active" ? "Disable" : "Enable"} ${s.name}`}
                          onClick={async () => {
                            try {
                              await api.updateSourceStatus(
                                Number(s.id),
                                s.status === "active" ? "disable" : "enable",
                              );
                              await onDiscoveryCompleted();
                            } catch (e) {
                              setError(String(e));
                            }
                          }}
                        >
                          {s.status === "active" ? "Disable" : "Enable"}
                        </button>
                      )}
                    {!jobsOnly && s.status === "quarantined" && (
                      <button
                        type="button"
                        className="btn"
                        onClick={async () => {
                          try {
                            const req = await api.updateSourceStatus(
                              Number(s.id),
                              "approve_quarantined",
                            );
                            const apId = Number(req.approval_id);
                            if (apId) {
                              setSourceApprovalConfirm({
                                sourceId: Number(s.id),
                                approvalId: apId,
                                name: String(s.name),
                                accessMethod: String(s.access_method || ""),
                              });
                            }
                          } catch (err) {
                            setError(String(err));
                          }
                        }}
                      >
                        Review & Approve
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!sourceFilter.trim() && visibleSources.length > 10 && (
          <div style={{ marginTop: "12px", textAlign: "center" }}>
            <button
              type="button"
              className="btn"
              onClick={() => setShowAllSources((v) => !v)}
            >
              {showAllSources
                ? "Show fewer boards"
                : `Show all ${visibleSources.length} job boards`}
            </button>
          </div>
        )}
      </section>
      <ConfirmDialog
        open={Boolean(sourceApprovalConfirm)}
        title={`Approve ${sourceApprovalConfirm?.name ?? "Source"}`}
        description={
          sourceApprovalConfirm?.accessMethod === "board"
            ? `Approve ${sourceApprovalConfirm.name} in the discovery registry and include this board in future direct searches?`
            : `Approve ${sourceApprovalConfirm?.name ?? ""} in the discovery registry? Review only — no connector will be installed.`
        }
        confirmLabel="Approve Source"
        onCancel={() => setSourceApprovalConfirm(null)}
        onConfirm={async () => {
          const target = sourceApprovalConfirm;
          setSourceApprovalConfirm(null);
          if (!target) return;
          try {
            await api.decideSourceApproval(target.approvalId, true);
            await api.updateSourceStatus(
              target.sourceId,
              "approve_quarantined",
              target.approvalId,
            );
            await onDiscoveryCompleted();
          } catch (err) {
            setError(String(err));
          }
        }}
      />
    </div>
  );
};
