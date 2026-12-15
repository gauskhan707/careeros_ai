import React, { useState } from 'react';
import { Globe, Play, PlusCircle, AlertTriangle } from 'lucide-react';
import { api } from '../api';

interface Props {
  sources: Array<Record<string, unknown>>;
  onDiscoveryCompleted: () => Promise<void>;
}

export const DiscoverySources: React.FC<Props> = ({ sources, onDiscoveryCompleted }) => {
  const [running, setRunning] = useState(false);
  const [lastRun, setLastRun] = useState<Record<string, unknown> | null>(null);
  const [inspectUrl, setInspectUrl] = useState('');
  const [inspectTitle, setInspectTitle] = useState('');
  const [inspectLoc, setInspectLoc] = useState('');
  const [inspectJd, setInspectJd] = useState('');
  const [inspectMsg, setInspectMsg] = useState('');
  const [error, setError] = useState('');

  const handleRunLive = async () => {
    setRunning(true);
    setError('');
    try {
      const res = await api.runDiscovery(undefined, 10);
      setLastRun(res);
      await onDiscoveryCompleted();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Discovery run failed');
    } finally {
      setRunning(false);
    }
  };

  const handleInspectUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setInspectMsg('');
    try {
      const res = await api.inspectUrl({
        url: inspectUrl,
        title_override: inspectTitle,
        location_override: inspectLoc,
        manual_description: inspectJd,
      });
      if (res.ok) {
        setInspectMsg(`Imported job #${String(res.job_id)} (${String(res.canonical_title)}) — status: ${String(res.verification_status)}`);
        setInspectUrl('');
        setInspectTitle('');
        setInspectLoc('');
        setInspectJd('');
        await onDiscoveryCompleted();
      } else {
        setError(String(res.error || 'Could not inspect URL; paste job description manually below.'));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'URL inspection failed');
    }
  };

  const summary = (lastRun?.summary as Record<string, unknown>) || null;
  const failures = (summary?.partial_failures as Array<Record<string, string>>) || [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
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
            <h2 className="card-title">Live Job Discovery & Source Health</h2>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.86rem' }}>
              Queries permitted free public APIs & direct company ATS boards. Partial failures are surfaced visibly.
            </p>
          </div>
          <button type="button" className="btn btn-primary" onClick={handleRunLive} disabled={running}>
            <Play size={16} />
            {running ? 'Running Live Discovery...' : 'Run Live Discovery Now'}
          </button>
        </div>

        <button className="btn" onClick={async()=>{try{const run=(await api.listDiscoveryRuns()).find(r=>r.status==='running');if(run){await api.cancelRun(Number(run.id));setInspectMsg('Cancellation requested. The current provider may finish first.')}else setInspectMsg('No running search found.')}catch(e){setError(String(e))}}}>Stop active search</button>
        {summary && (
          <div style={{ marginTop: '12px', padding: '12px', background: 'var(--surface-muted)', borderRadius: '10px' }}>
            <div style={{ display: 'flex', gap: '16px', flexWrap: 'wrap', fontSize: '0.9rem' }}>
              <span><strong>Run Status:</strong> {String(lastRun?.status)}</span>
              <span><strong>Fetched:</strong> {String(summary.total_fetched ?? 0)}</span>
              <span><strong>New Canonical:</strong> {String(summary.total_new_canonical ?? 0)}</span>
              <span><strong>Deduplicated:</strong> {String(summary.total_deduped ?? 0)}</span>
            </div>
            {failures.length > 0 && (
              <div style={{ marginTop: '8px', color: 'var(--warn)', fontSize: '0.85rem', display: 'flex', alignItems: 'center', gap: '6px' }}>
                <AlertTriangle size={15} />
                Partial coverage warnings: {failures.map((f) => `${f.source} (${f.reason})`).join('; ')}
              </div>
            )}
          </div>
        )}
      </section>

      <section className="card">
        <h3 className="card-title" style={{ marginBottom: '10px' }}>Manual URL / Restricted Portal Import</h3>
        <form onSubmit={handleInspectUrl} style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          <div className="grid-3">
            <div className="field">
              <label htmlFor="inspect-url">Job URL</label>
              <input id="inspect-url" required value={inspectUrl} onChange={(e) => setInspectUrl(e.target.value)} placeholder="https://..." />
            </div>
            <div className="field">
              <label htmlFor="inspect-title">Title (optional override)</label>
              <input id="inspect-title" value={inspectTitle} onChange={(e) => setInspectTitle(e.target.value)} placeholder="Data Scientist" />
            </div>
            <div className="field">
              <label htmlFor="inspect-loc">Location (optional)</label>
              <input id="inspect-loc" value={inspectLoc} onChange={(e) => setInspectLoc(e.target.value)} placeholder="Mumbai / Remote India" />
            </div>
          </div>
          <div className="field">
            <label htmlFor="inspect-jd">Paste Job Description (optional for login-walled sites like Naukri/LinkedIn)</label>
            <textarea id="inspect-jd" rows={2} value={inspectJd} onChange={(e) => setInspectJd(e.target.value)} />
          </div>
          <div>
            <button type="submit" className="btn">
              <PlusCircle size={15} /> Inspect & Add Posting
            </button>
          </div>
        </form>
      </section>

      <section className="card">
        <h3 className="card-title" style={{ marginBottom: '10px' }}>Source Registry ({sources.length})</h3>
        <div tabIndex={0} role="region" aria-label="Provider performance and controls" style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', minWidth: '680px', borderCollapse: 'collapse', fontSize: '0.85rem' }}>
            <thead>
              <tr style={{ textAlign: 'left', borderBottom: '1px solid var(--border)' }}>
                <th style={{ padding: '8px' }}>Source</th>
                <th style={{ padding: '8px' }}>Access</th>
                <th style={{ padding: '8px' }}>Status</th>
                <th style={{ padding: '8px' }}>Yield</th>
                <th style={{ padding: '8px' }}>Latency</th>
                <th style={{ padding: '8px' }}>Notes</th>
                <th style={{ padding: '8px' }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {sources.map((s) => (
                <tr key={String(s.id)} style={{ borderBottom: '1px solid var(--border)' }}>
                  <td style={{ padding: '8px', fontWeight: 600 }}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                      <Globe size={14} /> {String(s.name)}
                    </span>
                  </td>
                  <td style={{ padding: '8px' }}>{String(s.access_method)}</td>
                  <td style={{ padding: '8px' }}>
                    <span className={`badge ${s.status === 'active' ? 'badge-live' : s.status === 'quarantined' ? 'badge-warn' : 'badge-neutral'}`}>
                      {String(s.status)}
                    </span>
                  </td>
                  <td style={{ padding: '8px' }}>{String(s.yield_count ?? 0)}</td>
                  <td style={{ padding: '8px' }}>{s.last_successful_run_at?String(s.avg_latency_ms)+' ms':'—'}</td>
                  <td style={{ padding: '8px', color: 'var(--text-muted)', maxWidth: '300px' }}>{String(s.terms_notes || '')}{!!s.last_error&&<p style={{color:'var(--danger)'}}>{String(s.last_error)}</p>}</td>
                  <td style={{ padding: '8px' }}>
                    {['active','disabled'].includes(String(s.status)) && !s.requires_credentials && !s.cost_per_call_usd && ['public_api','rss','public_rss','official_api'].includes(String(s.access_method)) &&
                    <button className="btn" onClick={async()=>{try{await api.updateSourceStatus(Number(s.id),s.status==='active'?'disable':'enable');await onDiscoveryCompleted()}catch(e){setError(String(e))}}}>{s.status==='active'?'Disable':'Enable'}</button>}
                    {s.status === 'quarantined' && (
                      <button
                        type="button"
                        className="btn"
                        onClick={async () => {
                          const req = await api.updateSourceStatus(Number(s.id), 'approve_quarantined');
                          const apId = Number(req.approval_id);
                          if (apId && window.confirm(`Approve ${String(s.name)} in the registry? This does not install a connector.`)) {
                            await api.decideSourceApproval(apId, true);
                            await api.updateSourceStatus(Number(s.id), 'approve_quarantined', apId);
                            await onDiscoveryCompleted();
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
      </section>
    </div>
  );
};
