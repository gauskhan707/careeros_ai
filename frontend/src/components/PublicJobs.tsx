import { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Briefcase,
  ExternalLink,
  LockKeyhole,
  MapPin,
  Radar,
  Search,
  ShieldCheck,
} from "lucide-react";
import { api } from "../api";
import type { JobItem } from "../types";
import { safeHref } from "../utils/safeHref";
import { DiscoverySources } from "./DiscoverySources";
import "./PublicJobs.css";

const locations = [
  "All locations",
  "Remote India",
  "International remote",
  "Mumbai, Navi Mumbai & Thane",
  "Pune",
  "Hyderabad",
  "Bengaluru",
  "Delhi NCR",
  "Other Indian cities",
  "International relocation",
];
const pageSize = 12;
const initialFilters = {
  query: "",
  location: "",
  verified: false,
  junior: true,
  recent: false,
  fullTime: true,
};
const dateFormat = new Intl.DateTimeFormat("en-IN", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "Asia/Kolkata",
});

function PublicPosting({ job }: { job: JobItem }) {
  const verified = job.verification_status === "verified_open";
  const link = safeHref(job.official_apply_url);
  const indiaRemote = ["india_remote", "global_remote_india_eligible"].includes(
    job.remote_scope,
  );
  const minimum = job.experience_min_years;
  const experience =
    minimum === null
      ? "Experience unspecified"
      : minimum === 0
        ? "No minimum experience"
        : minimum + (minimum === 1 ? " year minimum" : " years minimum");
  return (
    <article className="posting card">
      <div className="posting-top">
        <span className={verified ? "badge badge-live" : "badge badge-neutral"}>
          {verified
            ? "Verified open"
            : job.verification_status === "probably_open"
              ? "Likely open"
              : "Check availability"}
        </span>
        <span>
          {job.posted_at
            ? "Posted " + dateFormat.format(new Date(job.posted_at))
            : "Posting date unavailable"}
        </span>
      </div>
      <div>
        <h3>{job.canonical_title}</h3>
        <strong>{job.employer_name}</strong>
      </div>
      <div className="posting-location">
        <MapPin size={15} aria-hidden />
        {job.location_raw || locations[job.geo_tier] || "Check location"}
        {job.work_mode === "remote" &&
          (indiaRemote ? " · Remote from India" : " · Check India eligibility")}
        {job.geo_tier === 9 &&
          (job.legal_eligibility?.visa_sponsorship?.status === "confirmed"
            ? " · Sponsorship mentioned · Check conditions"
            : " · Relocation mentioned · Check visa requirements")}
      </div>
      <div className="posting-terms">
        <span>
          {job.employment_type === "full_time"
            ? "Full time"
            : "Hours unspecified"}
        </span>
        <span>{experience}</span>
        {job.salary_known && job.salary_min != null && (
          <span>
            {job.salary_currency} {job.salary_min.toLocaleString("en-IN")}+ /{" "}
            {job.salary_period}
          </span>
        )}
      </div>
      {job.required_skills.length > 0 && (
        <p>{job.required_skills.slice(0, 6).join(" · ")}</p>
      )}
      <details>
        <summary>Posting &amp; sources ({job.sources.length})</summary>
        {job.remote_restrictions_text && <p>{job.remote_restrictions_text}</p>}
        <p className="posting-copy">
          {job.description_sanitized ||
            "Review the source for the full description."}
        </p>
        {job.sources.map((source, i) => {
          const url = safeHref(source.source_url);
          return (
            <p key={i}>
              {url ? (
                <a href={url} target="_blank" rel="noopener noreferrer">
                  {source.source_name}
                </a>
              ) : (
                source.source_name
              )}
              {source.attribution_text && " · " + source.attribution_text}
            </p>
          );
        })}
      </details>
      <div className="posting-foot">
        <span>{job.sources[0]?.source_name || "Public listing"}</span>
        {link ? (
          <a
            className="btn btn-primary"
            href={link}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={
              "View opening for " +
              job.canonical_title +
              " at " +
              job.employer_name
            }
          >
            View opening <ExternalLink size={15} aria-hidden />
          </a>
        ) : (
          <span>Check source links above</span>
        )}
      </div>
    </article>
  );
}

export function PublicJobs() {
  const [showSources, setShowSources] = useState(false);
  const [sources, setSources] = useState<Array<Record<string, unknown>>>([]);
  const [sourceError, setSourceError] = useState(false);
  const [revision, refresh] = useState(0);
  const [filters, setFilters] = useState(initialFilters);
  const [page, setPage] = useState(0);
  const [list, setList] = useState<{ items: JobItem[]; total: number } | null>(
    null,
  );
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const filter = (updates: Partial<typeof initialFilters>) => {
    setPage(0);
    setFilters((prev) => ({ ...prev, ...updates }));
  };
  const reload = useCallback(async () => {
    setSourceError(false);
    try {
      setSources(await api.listSources());
    } catch {
      setSourceError(true);
    }
    refresh((v) => v + 1);
  }, []);
  useEffect(() => {
    void reload();
  }, [reload]);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    const timer = window.setTimeout(async () => {
      try {
        const response = await api.listJobs({
          include_demo: false,
          target_only: true,
          junior_only: filters.junior,
          employment_type: filters.fullTime ? "full_time" : "",
          q: filters.query.trim(),
          geo_tier: filters.location === "remote" ? "" : filters.location,
          work_mode: filters.location === "remote" ? "remote" : "",
          verified_only: filters.verified,
          sort_by: filters.recent ? "newest" : "geo_priority",
          offset: page * pageSize,
          limit: pageSize,
        });
        if (active) {
          setList(response);
          if (page && response.total <= page * pageSize) setPage(0);
        }
      } catch {
        if (active)
          setError("Could not refresh public listings. Please try again.");
      } finally {
        if (active) setLoading(false);
      }
    }, 200);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [filters, page, revision]);

  const switchView = (next: boolean) => {
    setShowSources(next);
    window.scrollTo?.(0, 0);
  };
  return (
    <div className="public-board">
      <a href="#board-main" className="skip">
        Skip to jobs
      </a>
      <header>
        <div className="board-top">
          <div className="access-brand">
            <span className="brand-mark">
              <Briefcase size={18} aria-hidden />
            </span>
            CareerOS AI
          </div>
          <nav aria-label="Public job search">
            <button
              className="nav-btn"
              aria-current={!showSources ? "page" : undefined}
              onClick={() => switchView(false)}
            >
              <Search size={17} aria-hidden /> Jobs
              {list ? " (" + list.total + ")" : ""}
            </button>
            <button
              className="nav-btn"
              aria-current={showSources ? "page" : undefined}
              onClick={() => switchView(true)}
            >
              <Radar size={17} aria-hidden /> Job sources
            </button>
          </nav>
          <button
            type="button"
            className="btn"
            aria-label="Lock workspace"
            onClick={() => {
              sessionStorage.removeItem("careeros_auth_token");
              window.dispatchEvent(new CustomEvent("careeros-locked"));
            }}
          >
            <LockKeyhole size={15} aria-hidden /> Lock
          </button>
        </div>
      </header>
      <main id="board-main" tabIndex={-1}>
        <div className="board-hero">
          <div>
            <div className="board-kicker">
              <ShieldCheck size={16} aria-hidden /> Public listings only
            </div>
            <h1>
              {showSources
                ? "Search job boards"
                : "Data science & machine learning"}
            </h1>
            <p>
              {showSources
                ? "Search totals include leads and listings outside your filters. Daily searches run separately on your PC."
                : "Your résumé and Gmail stay on your PC. These listings are filtered by role and location, without a personal match score."}
            </p>
          </div>
          <button
            className="btn btn-primary"
            onClick={() => switchView(!showSources)}
          >
            {showSources ? "Browse jobs" : "Search job boards"}{" "}
            <ArrowRight size={16} aria-hidden />
          </button>
        </div>
        {sourceError && (
          <p role="alert" className="banner banner-error">
            Could not refresh sources.{" "}
            <button className="btn" onClick={reload}>
              Retry
            </button>
          </p>
        )}
        <div hidden={!showSources}>
          {sources.length > 0 ? (
            <DiscoverySources
              jobsOnly
              sources={sources}
              onDiscoveryCompleted={reload}
            />
          ) : (
            !sourceError && <p role="status">Loading job boards…</p>
          )}
        </div>
        {!showSources && (
          <>
            <section
              className="board-filters card"
              aria-label="Filter public jobs"
            >
              <div className="board-fields">
                <label className="field">
                  Role, company or city
                  <input
                    type="search"
                    value={filters.query}
                    placeholder="Search the listings"
                    onChange={(e) => filter({ query: e.target.value })}
                  />
                </label>
                <label className="field">
                  Location
                  <select
                    value={filters.location}
                    onChange={(e) => filter({ location: e.target.value })}
                  >
                    <option value="">All locations</option>
                    <option value="remote">All remote</option>
                    {locations.slice(1).map((label, i) => (
                      <option key={label} value={i + 1}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  Sort by
                  <select
                    value={filters.recent ? "new" : "geo"}
                    onChange={(e) =>
                      filter({ recent: e.target.value === "new" })
                    }
                  >
                    <option value="geo">Location priority</option>
                    <option value="new">Newest first</option>
                  </select>
                </label>
              </div>
              <div className="board-options">
                <label>
                  <input
                    type="checkbox"
                    checked={filters.fullTime}
                    onChange={(e) => filter({ fullTime: e.target.checked })}
                  />{" "}
                  Full time only
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={filters.junior}
                    onChange={(e) => filter({ junior: e.target.checked })}
                  />{" "}
                  Up to 2 years or unspecified
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={filters.verified}
                    onChange={(e) => filter({ verified: e.target.checked })}
                  />{" "}
                  Verified open only
                </label>
                <button className="btn" onClick={() => filter(initialFilters)}>
                  Reset filters
                </button>
              </div>
            </section>
            {error ? (
              <p className="banner banner-error" role="alert">
                {error}{" "}
                <button className="btn" onClick={reload}>
                  Retry
                </button>
              </p>
            ) : loading ? (
              <p role="status">Loading public jobs…</p>
            ) : (
              list && (
                <>
                  <h2 className="board-result" aria-live="polite">
                    {list.total} {list.total === 1 ? "opening" : "openings"}
                  </h2>
                  {list.total === 0 ? (
                    <div className="card">
                      <p>
                        No postings fit these filters. Search job boards for new
                        listings, or adjust the filters above.
                      </p>
                      <button
                        className="btn btn-primary"
                        onClick={() => switchView(true)}
                      >
                        Go to job sources
                      </button>
                    </div>
                  ) : (
                    <div className="board-grid">
                      {list.items.map((job) => (
                        <PublicPosting key={job.id} job={job} />
                      ))}
                    </div>
                  )}
                  {list.total > pageSize && (
                    <nav
                      className="board-pagination"
                      aria-label="Results pages"
                    >
                      <button
                        className="btn"
                        disabled={!page}
                        onClick={() => {
                          setPage(page - 1);
                          switchView(false);
                        }}
                      >
                        <ArrowLeft size={15} aria-hidden /> Previous
                      </button>
                      <span>
                        {page + 1} / {Math.ceil(list.total / pageSize)}
                      </span>
                      <button
                        className="btn"
                        disabled={(page + 1) * pageSize >= list.total}
                        onClick={() => {
                          setPage(page + 1);
                          switchView(false);
                        }}
                      >
                        Next <ArrowRight size={15} aria-hidden />
                      </button>
                    </nav>
                  )}
                </>
              )
            )}
          </>
        )}
      </main>
    </div>
  );
}
