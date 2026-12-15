import React, { useState } from 'react';
import { CheckCircle2, Download, FileUp, Plus, Sparkles, Trash2 } from 'lucide-react';
import type { ProfileData, ResumeVersion, SkillEvidenceItem } from '../types';
import { api } from '../api';

interface Props {
  profile: ProfileData;
  onUpdated: (profile: ProfileData) => void;
  onReloadAll: () => Promise<void>;
}

export const ProfileOnboarding: React.FC<Props> = ({ profile, onUpdated, onReloadAll }) => {
  const [form, setForm] = useState({
    full_name: profile.full_name,
    email: profile.email,
    phone: profile.phone,
    headline: profile.headline,
    summary: profile.summary,
    city: profile.city,
    state: profile.state,
    country: profile.country,
    notice_period_days: profile.notice_period_days ?? 0,
    experience_months_verified: profile.experience_months_verified,
    needs_sponsorship: profile.needs_sponsorship,
    visa_notes: profile.visa_notes,
    github: profile.links.github || '',
    portfolio: profile.links.portfolio || '',
    target_roles_csv: profile.preferences.target_roles.join(', '),
    mumbai_radius_km: profile.preferences.mumbai_radius_km,
    salary_min: profile.preferences.salary_min ?? '',
    salary_currency: profile.preferences.salary_currency,
  });
  const [evidence, setEvidence] = useState<SkillEvidenceItem[]>(profile.skill_evidence);
  const [pendingResume, setPendingResume] = useState<ResumeVersion | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>('');
  const [error, setError] = useState<string>('');

  const syncFromProfile = (p: ProfileData) => {
    setForm({
      full_name: p.full_name,
      email: p.email,
      phone: p.phone,
      headline: p.headline,
      summary: p.summary,
      city: p.city,
      state: p.state,
      country: p.country,
      notice_period_days: p.notice_period_days ?? 0,
      experience_months_verified: p.experience_months_verified,
      needs_sponsorship: p.needs_sponsorship,
      visa_notes: p.visa_notes,
      github: p.links.github || '',
      portfolio: p.links.portfolio || '',
      target_roles_csv: p.preferences.target_roles.join(', '),
      mumbai_radius_km: p.preferences.mumbai_radius_km,
      salary_min: p.preferences.salary_min ?? '',
      salary_currency: p.preferences.salary_currency,
    });
    setEvidence(p.skill_evidence);
  };

  const handleResumeUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const rv = await api.uploadResume(file);
      setPendingResume(rv);
      const parsed = rv.parsed_facts as Record<string, unknown>;
      const contact = (parsed.contact as Record<string, string>) || {};
      const links = (parsed.links as Record<string, string>) || {};
      const emp = (parsed.employment as Array<Record<string, unknown>>) || [];
      const intern = (parsed.internships as Array<Record<string, unknown>>) || [];
      const proj = (parsed.projects as Array<Record<string, unknown>>) || [];
      const edu = (parsed.education as Array<Record<string, unknown>>) || [];
      const skills = (parsed.skills as string[]) || [];

      setForm((prev) => ({
        ...prev,
        full_name: contact.full_name || prev.full_name,
        email: contact.email || prev.email,
        phone: contact.phone || prev.phone,
        summary: String(parsed.summary || prev.summary),
        github: links.github || prev.github,
        portfolio: links.portfolio || prev.portfolio,
        experience_months_verified: Number(parsed.experience_months_employment_only ?? prev.experience_months_verified),
      }));

      const mapped: SkillEvidenceItem[] = [
        ...emp.map((x) => ({
          category: 'employment' as const,
          title: String(x.title || ''),
          organization: String(x.organization || ''),
          location: '',
          start_date: String(x.start_date || ''),
          end_date: String(x.end_date || ''),
          is_current: Boolean(x.is_current),
          duration_months: Number(x.duration_months || 0),
          description: String(x.description || ''),
          skills: [],
          evidence_url: String(x.evidence_url || ''),
          verified_by_user: false,
        })),
        ...intern.map((x) => ({
          category: 'internship' as const,
          title: String(x.title || ''),
          organization: String(x.organization || ''),
          location: '',
          start_date: String(x.start_date || ''),
          end_date: String(x.end_date || ''),
          is_current: Boolean(x.is_current),
          duration_months: Number(x.duration_months || 0),
          description: String(x.description || ''),
          skills: [],
          evidence_url: String(x.evidence_url || ''),
          verified_by_user: false,
        })),
        ...proj.map((x) => ({
          category: 'project' as const,
          title: String(x.title || ''),
          organization: String(x.organization || ''),
          location: '',
          start_date: String(x.start_date || ''),
          end_date: String(x.end_date || ''),
          is_current: false,
          duration_months: Number(x.duration_months || 0),
          description: String(x.description || ''),
          skills: [],
          evidence_url: String(x.evidence_url || ''),
          verified_by_user: false,
        })),
        ...edu.map((x) => ({
          category: 'education' as const,
          title: String(x.title || ''),
          organization: String(x.organization || ''),
          location: '',
          start_date: String(x.start_date || ''),
          end_date: String(x.end_date || ''),
          is_current: false,
          duration_months: Number(x.duration_months || 0),
          description: String(x.description || ''),
          skills: [],
          evidence_url: '',
          verified_by_user: false,
        })),
      ];
      if (skills.length > 0) {
        mapped.push({
          category: 'skill',
          title: 'Confirmed Technical Skills',
          organization: '',
          location: '',
          start_date: '',
          end_date: '',
          is_current: false,
          duration_months: 0,
          description: skills.join(', '),
          skills,
          evidence_url: '',
          verified_by_user: false,
        });
      }
      setEvidence(mapped);
      setMessage(`Parsed ${rv.original_filename}. Review separated sections below and click Confirm & Save.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setBusy(false);
    }
  };

  const handleSave = async (confirm: boolean) => {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const profilePayload = {
        full_name: form.full_name,
        email: form.email,
        phone: form.phone,
        headline: form.headline,
        summary: form.summary,
        city: form.city,
        state: form.state,
        country: form.country,
        notice_period_days: Number(form.notice_period_days) || 0,
        experience_months_verified: Number(form.experience_months_verified) || 0,
        needs_sponsorship: form.needs_sponsorship,
        visa_notes: form.visa_notes,
        links: {
          ...(form.github ? { github: form.github } : {}),
          ...(form.portfolio ? { portfolio: form.portfolio } : {}),
        },
        confirm,
      };
      const preferencesPayload = {
        target_roles: form.target_roles_csv
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        mumbai_radius_km: Number(form.mumbai_radius_km) || 45,
        salary_min: form.salary_min === '' ? null : Number(form.salary_min),
        salary_currency: form.salary_currency,
      };

      let updated: ProfileData;
      if (pendingResume) {
        updated = await api.confirmResume({
          resume_version_id: pendingResume.id,
          profile: profilePayload,
          skill_evidence: evidence.map((ev) => ({ ...ev, verified_by_user: true })),
          preferences: preferencesPayload,
        });
        setPendingResume(null);
      } else {
        updated = await api.updateProfile({
          ...profilePayload,
          skill_evidence: evidence,
          preferences: preferencesPayload,
        });
      }
      onUpdated(updated);
      syncFromProfile(updated);
      setMessage(`Saved profile version v${updated.version}${confirm ? ' (Confirmed)' : ''}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Save failed');
    } finally {
      setBusy(false);
    }
  };

  const handleSeedDemo = async () => {
    setBusy(true);
    setError('');
    try {
      await api.seedDemo();
      await onReloadAll();
      const fresh = await api.getProfile();
      syncFromProfile(fresh);
      setMessage('Loaded synthetic 6-month test profile & clearly labeled demo jobs.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to seed demo');
    } finally {
      setBusy(false);
    }
  };

  const handleExport = async () => {
    const bundle = await api.exportProfile();
    const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `careeros-profile-v${profile.version}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleDelete = async () => {
    if (!window.confirm('Delete your saved profile, uploaded resumes, and personal records?')) return;
    setBusy(true);
    try {
      await api.deleteProfile(false);
      await onReloadAll();
      const fresh = await api.getProfile();
      syncFromProfile(fresh);
      setMessage('Profile and uploaded resume files deleted cleanly.');
    } finally {
      setBusy(false);
    }
  };

  const addEvidenceRow = (category: SkillEvidenceItem['category']) => {
    setEvidence((prev) => [
      ...prev,
      {
        category,
        title: '',
        organization: '',
        location: '',
        start_date: '',
        end_date: '',
        is_current: false,
        duration_months: 0,
        description: '',
        skills: [],
        evidence_url: '',
        verified_by_user: true,
      },
    ]);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
      {profile.source_mode === 'sample_fixture' && (
        <div className="banner banner-demo" role="status">
          <span>
            <strong>Synthetic 6-Month Test Profile Active:</strong> This is sample fixture data for safe evaluation — upload your own résumé anytime to switch to live mode.
          </span>
        </div>
      )}
      {error && (
        <div className="banner banner-error" role="alert">
          <span>{error}</span>
        </div>
      )}
      {message && (
        <div className="banner banner-info" role="status">
          <span>{message}</span>
        </div>
      )}

      <section className="card" aria-labelledby="upload-heading">
        <div className="card-header">
          <div>
            <h2 id="upload-heading" className="card-title">1. Résumé Upload & Quick Actions</h2>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.88rem' }}>
              Accepts PDF, DOCX, TXT, or Markdown (≤10 MB). Stored privately on this machine — never committed to Git.
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
            <label className="btn btn-primary" style={{ cursor: 'pointer' }}>
              <FileUp size={16} />
              Upload Résumé
              <input
                type="file"
                accept=".pdf,.docx,.txt,.md"
                onChange={handleResumeUpload}
                style={{ display: 'none' }}
                disabled={busy}
              />
            </label>
            <button type="button" className="btn" onClick={handleSeedDemo} disabled={busy}>
              <Sparkles size={16} />
              Load 6-Month Sample Fixture
            </button>
            <button type="button" className="btn" onClick={handleExport} disabled={busy}>
              <Download size={16} />
              Export JSON
            </button>
            <button type="button" className="btn btn-danger" onClick={handleDelete} disabled={busy}>
              <Trash2 size={16} />
              Delete Profile
            </button>
          </div>
        </div>
      </section>

      <section className="card" aria-labelledby="facts-heading">
        <div className="card-header">
          <h2 id="facts-heading" className="card-title">
            2. Structured Profile Facts (v{profile.version})
          </h2>
          <span className={`badge ${profile.confirmed_by_user_at ? 'badge-live' : 'badge-warn'}`}>
            {profile.confirmed_by_user_at ? 'Confirmed' : 'Needs Confirmation'}
          </span>
        </div>
        <div className="grid-3">
          <div className="field">
            <label htmlFor="full-name">Full Name</label>
            <input id="full-name" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="email">Email</label>
            <input id="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="phone">Phone</label>
            <input id="phone" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="city">City</label>
            <input id="city" value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="country">Country</label>
            <input id="country" value={form.country} onChange={(e) => setForm({ ...form, country: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="exp-months">Verified Employment Months</label>
            <input
              id="exp-months"
              type="number"
              min={0}
              value={form.experience_months_verified}
              onChange={(e) => setForm({ ...form, experience_months_verified: Number(e.target.value) })}
            />
          </div>
          <div className="field">
            <label htmlFor="github-url">GitHub URL</label>
            <input id="github-url" value={form.github} onChange={(e) => setForm({ ...form, github: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="notice-days">Notice Period (Days)</label>
            <input
              id="notice-days"
              type="number"
              min={0}
              value={form.notice_period_days}
              onChange={(e) => setForm({ ...form, notice_period_days: Number(e.target.value) })}
            />
          </div>
          <div className="field">
            <label htmlFor="salary-min">Min Expected Salary ({form.salary_currency}/yr)</label>
            <input
              id="salary-min"
              type="number"
              value={form.salary_min}
              onChange={(e) => setForm({ ...form, salary_min: e.target.value })}
            />
          </div>
        </div>
        <div className="grid-2" style={{ marginTop: '12px' }}>
          <div className="field">
            <label htmlFor="target-roles">Target Roles (comma-separated)</label>
            <input
              id="target-roles"
              value={form.target_roles_csv}
              onChange={(e) => setForm({ ...form, target_roles_csv: e.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="mumbai-radius">Mumbai / Navi Mumbai / Thane Radius (km)</label>
            <input
              id="mumbai-radius"
              type="number"
              min={5}
              max={200}
              value={form.mumbai_radius_km}
              onChange={(e) => setForm({ ...form, mumbai_radius_km: Number(e.target.value) })}
            />
          </div>
        </div>
      </section>

      <section className="card" aria-labelledby="evidence-heading">
        <div className="card-header">
          <div>
            <h2 id="evidence-heading" className="card-title">
              3. Separated Evidence (Employment vs Internships vs Projects vs Education)
            </h2>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.86rem' }}>
              CareerOS never merges academic projects or internships into full-time employment years.
            </p>
          </div>
          <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => addEvidenceRow('employment')}>
              <Plus size={14} /> Employment
            </button>
            <button type="button" className="btn" onClick={() => addEvidenceRow('internship')}>
              <Plus size={14} /> Internship
            </button>
            <button type="button" className="btn" onClick={() => addEvidenceRow('project')}>
              <Plus size={14} /> Project
            </button>
          </div>
        </div>
        {evidence.length === 0 ? (
          <p style={{ color: 'var(--text-muted)' }}>No evidence entries yet. Upload a résumé or load the 6-month sample fixture.</p>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {evidence.map((ev, idx) => (
              <div
                key={`${ev.category}-${idx}`}
                style={{
                  border: '1px solid var(--border)',
                  borderRadius: '10px',
                  padding: '12px',
                  display: 'grid',
                  gridTemplateColumns: '130px 1fr 1fr 90px auto',
                  gap: '10px',
                  alignItems: 'center',
                }}
              >
                <span className="badge badge-neutral" style={{ textTransform: 'capitalize', justifyContent: 'center' }}>
                  {ev.category}
                </span>
                <input
                  aria-label={`Title ${idx + 1}`}
                  placeholder="Title / Role"
                  value={ev.title}
                  onChange={(e) =>
                    setEvidence((prev) => prev.map((row, i) => (i === idx ? { ...row, title: e.target.value } : row)))
                  }
                  style={{ padding: '7px 10px', border: '1px solid var(--border)', borderRadius: '8px' }}
                />
                <input
                  aria-label={`Organization ${idx + 1}`}
                  placeholder="Organization"
                  value={ev.organization}
                  onChange={(e) =>
                    setEvidence((prev) =>
                      prev.map((row, i) => (i === idx ? { ...row, organization: e.target.value } : row)),
                    )
                  }
                  style={{ padding: '7px 10px', border: '1px solid var(--border)', borderRadius: '8px' }}
                />
                <input
                  aria-label={`Months ${idx + 1}`}
                  type="number"
                  min={0}
                  value={ev.duration_months}
                  onChange={(e) =>
                    setEvidence((prev) =>
                      prev.map((row, i) => (i === idx ? { ...row, duration_months: Number(e.target.value) } : row)),
                    )
                  }
                  style={{ padding: '7px 10px', border: '1px solid var(--border)', borderRadius: '8px' }}
                />
                <button
                  type="button"
                  className="btn btn-danger"
                  aria-label={`Remove entry ${idx + 1}`}
                  onClick={() => setEvidence((prev) => prev.filter((_, i) => i !== idx))}
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
          </div>
        )}
        <div style={{ marginTop: '16px', display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
          <button type="button" className="btn" onClick={() => handleSave(false)} disabled={busy}>
            Save Draft
          </button>
          <button type="button" className="btn btn-primary" onClick={() => handleSave(true)} disabled={busy}>
            <CheckCircle2 size={16} />
            Confirm & Save Profile
          </button>
        </div>
      </section>
    </div>
  );
};
