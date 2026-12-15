import React from 'react';
import { ShieldCheck } from 'lucide-react';
import type { SystemStatus } from '../types';

interface Props {
  status: SystemStatus | null;
  auditEvents: Array<Record<string, unknown>>;
}

export const SystemSettings: React.FC<Props> = ({ status, auditEvents }) => {
  if (!status) {
    return <div className="card">Loading system settings...</div>;
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      <section className="card">
        <div className="card-header">
          <h2 className="card-title">Security, Privacy & Runtime Posture</h2>
          <span className="badge badge-live">
            <ShieldCheck size={14} /> Dry-Run Default: {status.dry_run_default ? 'ON' : 'OFF'}
          </span>
        </div>
        <div className="grid-3">
          <div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Database Dialect</div>
            <div style={{ fontWeight: 650 }}>{status.database_dialect}</div>
          </div>
          <div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Timezone</div>
            <div style={{ fontWeight: 650 }}>{status.timezone}</div>
          </div>
          <div>
            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Monthly Spend Cap</div>
            <div style={{ fontWeight: 650 }}>${status.monthly_budget_usd.toFixed(2)}</div>
          </div>
        </div>
      </section>

      <section className="card">
        <h3 className="card-title" style={{ marginBottom: '10px' }}>Configured External Integrations (Non-Secret Flags)</h3>
        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
          {Object.entries(status.capabilities).map(([k, enabled]) => (
            <span key={k} className={`badge ${enabled ? 'badge-live' : 'badge-neutral'}`}>
              {k}: {enabled ? 'Configured' : 'Disabled (No Key)'}
            </span>
          ))}
        </div>
      </section>

      <section className="card">
        <h3 className="card-title" style={{ marginBottom: '10px' }}>Recent Redacted Audit Events</h3>
        {auditEvents.length === 0 ? (
          <p style={{ color: 'var(--text-muted)', margin: 0 }}>No audit events recorded yet.</p>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.85rem' }}>
              <thead>
                <tr style={{ textAlign: 'left', borderBottom: '1px solid var(--border)' }}>
                  <th style={{ padding: '6px' }}>Event</th>
                  <th style={{ padding: '6px' }}>Actor</th>
                  <th style={{ padding: '6px' }}>Action</th>
                  <th style={{ padding: '6px' }}>Outcome</th>
                </tr>
              </thead>
              <tbody>
                {auditEvents.map((ev, idx) => (
                  <tr key={idx} style={{ borderBottom: '1px solid var(--border)' }}>
                    <td style={{ padding: '6px' }}>{String(ev.event_type || '')}</td>
                    <td style={{ padding: '6px' }}>{String(ev.actor || '')}</td>
                    <td style={{ padding: '6px' }}>{String(ev.action || '')}</td>
                    <td style={{ padding: '6px' }}>{String(ev.outcome || '')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
};
