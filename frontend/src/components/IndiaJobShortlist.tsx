import { useState } from "react";
import { api } from "../api";
import { safeHref } from "../utils/safeHref";

const cities = ["Mumbai", "Pune", "Hyderabad", "Bengaluru", "Noida"];
const statuses: Record<string, string> = {
  ok: "Public leads found",
  no_public_results: "No public results found",
  not_requested: "Skipped after a provider limit or error",
  cancelled: "Cancelled before request",
  provider_error: "Search unavailable",
  timeout: "Timed out (held for reconciliation)",
  malformed_response: "Malformed provider payload",
};

interface ShortlistProps {
  onCompleted?: () => Promise<void>;
}

export function IndiaJobShortlist({ onCompleted }: ShortlistProps = {}) {
  const [role, setRole] = useState("Data Scientist");
  const [location, setLocation] = useState(cities[0]);
  const [maxResults, setMaxResults] = useState(20);
  const [pageNum, setPageNum] = useState(1);
  const [transientOnly, setTransientOnly] = useState(false);
  const [preview, setPreview] = useState<{
    id: number;
    count: number;
    max: number;
    provider: string;
    credits: number | null;
    limit: number;
    transient: boolean;
  } | null>(null);
  const [replyMeta, setReplyMeta] = useState<{
    settlement?: Record<string, number>;
    status?: string;
    funnel?: Record<string, unknown>;
    persisted?: {
      transient_only?: boolean;
      created_count: number;
      deduped_count: number;
      skipped_generic_pages: number;
    };
  } | null>(null);
  const [result, setResult] =
    useState<Awaited<ReturnType<typeof api.searchIndiaShortlist>>["boards"]>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(approved = false) {
    setBusy(true);
    setError("");
    if (!approved) {
      setPreview(null);
      setResult(undefined);
      setReplyMeta(null);
    }
    try {
      const hasCustomOpts = maxResults !== 20 || pageNum !== 1 || transientOnly;
      const reply = hasCustomOpts
        ? await api.searchIndiaShortlist(
            role.trim(),
            location,
            approved ? preview?.id : undefined,
            {
              maxResults,
              page: pageNum,
              transientOnly,
            },
          )
        : await api.searchIndiaShortlist(
            role.trim(),
            location,
            approved ? preview?.id : undefined,
          );
      if (reply.boards) {
        setResult(reply.boards);
        setReplyMeta({
          settlement: reply.settlement,
          status: reply.status,
          funnel: reply.funnel,
          persisted: reply.persisted,
        });
        setPreview(null);
        if (onCompleted) await onCompleted();
      } else if (
        reply.approval_id &&
        reply.request_count !== undefined &&
        reply.maximum_usd !== undefined
      ) {
        setPreview({
          id: reply.approval_id,
          count: reply.request_count,
          max: reply.maximum_usd,
          provider: reply.provider ?? "Search provider",
          credits: reply.credits ?? null,
          limit: reply.max_results_per_query ?? maxResults,
          transient: reply.transient_only ?? transientOnly,
        });
      }
    } catch (err) {
      setPreview(null);
      setError(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-labelledby="india-shortlist-heading">
      <h3 className="card-title" id="india-shortlist-heading">
        Search 15 India job boards and the public web
      </h3>
      <p>
        Choose one city per search. Usable job links become unverified leads in
        Opportunity Feed; generic directory pages stay excluded from vacancies.
        No portals are logged in and no applications are sent.
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void run();
        }}
      >
        <div className="grid-3">
          <label className="field">
            Search role
            <input
              required
              maxLength={80}
              value={role}
              disabled={busy}
              onChange={(event) => {
                setRole(event.target.value);
                setPreview(null);
                setResult(undefined);
                setReplyMeta(null);
              }}
            />
          </label>
          <label className="field">
            Search city
            <select
              value={location}
              disabled={busy}
              onChange={(event) => {
                setLocation(event.target.value);
                setPreview(null);
                setResult(undefined);
                setReplyMeta(null);
              }}
            >
              {cities.map((city) => (
                <option key={city}>{city}</option>
              ))}
            </select>
          </label>
          <label className="field">
            Max results per query
            <input
              type="number"
              min={1}
              max={20}
              value={maxResults}
              disabled={busy}
              onChange={(event) => {
                setMaxResults(Math.max(1, Math.min(20, Number(event.target.value) || 20)));
                setPreview(null);
              }}
            />
          </label>
        </div>
        <div style={{ display: "flex", gap: "16px", alignItems: "center", flexWrap: "wrap", margin: "8px 0" }}>
          <label className="field" style={{ width: "120px" }}>
            Page (Brave only)
            <input
              type="number"
              min={1}
              max={5}
              value={pageNum}
              disabled={busy}
              onChange={(event) => {
                setPageNum(Math.max(1, Math.min(5, Number(event.target.value) || 1)));
                setPreview(null);
              }}
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={transientOnly}
              disabled={busy}
              onChange={(event) => {
                setTransientOnly(event.target.checked);
                setPreview(null);
              }}
            />
            Transient preview only (do not persist leads)
          </label>
        </div>
        <button className="btn" type="submit" disabled={busy || !role.trim()}>
          Review Search
        </button>
      </form>
      {preview && (
        <p>
          Send the role and city to {preview.provider} for up to {preview.count} requests
          (up to {preview.limit} results per query, page {pageNum}).
          {preview.transient ? " Results will only appear here." : " Save lead titles and links to your feed."}
          {preview.credits === null ? ` Maximum estimated cost US$${preview.max.toFixed(5)}.` : ` Up to ${preview.credits} Tavily credits. Keep pay-as-you-go off in Tavily.`}{" "}
          <button
            className="btn btn-primary"
            type="button"
            disabled={busy}
            onClick={() => void run(true)}
          >
            Approve & Search
          </button>
        </p>
      )}
      {busy && (
        <p role="status">
          {preview
            ? "Searching boards and the public web…"
            : "Preparing search…"}
        </p>
      )}
      {error && (
        <p className="banner banner-error" role="alert">
          {error}
        </p>
      )}
      {result && (
        <div aria-label="Search results">
          <p>
            {result.reduce((count, board) => count + board.leads.length, 0)}{" "}
            public leads. Check that listings are still open before applying.
          </p>
          {replyMeta?.status && replyMeta.status !== "completed" && (
            <p className="banner banner-warning" role="status">
              Search {replyMeta.status}. {replyMeta.settlement?.uncertain_held_count ?? 0} requests have uncertain charges.
            </p>
          )}
          {replyMeta?.persisted && !replyMeta.persisted.transient_only && (
            <p className="banner banner-info">
              Saved {replyMeta.persisted.created_count} new public lead(s) to Feed (deduped{" "}
              {replyMeta.persisted.deduped_count}; skipped {replyMeta.persisted.skipped_generic_pages}{" "}
              generic hub page(s)). Attempted {replyMeta.settlement?.attempted_count ?? 0}, skipped{" "}
              {replyMeta.settlement?.released_requests ?? 0}.
            </p>
          )}
          {result.map((board) => (
            <details key={board.name} open={board.leads.length > 0}>
              <summary>
                {board.name}:{" "}
                {statuses[board.status] ?? "Search provider stopped"}
                {["ok", "no_public_results"].includes(board.status) && ` (${board.leads.length})`}
              </summary>
              {board.leads.length > 0 && (
                <ul>
                  {board.leads.map((lead) => {
                    const safeLeadUrl = safeHref(lead.url);
                    return (
                      <li key={lead.url}>
                        {safeLeadUrl ? (
                          <a
                            href={safeLeadUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            {lead.title}
                          </a>
                        ) : (
                          <span>{lead.title} [Unsafe link blocked]</span>
                        )}
                        {lead.is_generic_page && " [Generic Hub · Not Imported]"}
                        {lead.summary && <div>{lead.summary}</div>}
                      </li>
                    );
                  })}
                </ul>
              )}
            </details>
          ))}
        </div>
      )}
    </section>
  );
}
