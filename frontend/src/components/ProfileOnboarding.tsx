import React, { useState } from 'react';
import { CheckCircle2, Download, FileUp, Plus, Sparkles, Trash2 } from 'lucide-react';
import type { ProfileData, ResumeVersion, SkillEvidenceItem } from '../types';
import { api } from '../api';
import { safeHref } from '../utils/safeHref';
import { ConfirmDialog } from './ConfirmDialog';

interface Props {
  profile: ProfileData;
  onUpdated: (profile: ProfileData) => void;
  onReloadAll: () => Promise<void>;
}

export const ProfileOnboarding: React.FC<Props> = ({ profile, onUpdated, onReloadAll }) => {
  const [weights, setWeights] = useState(profile.preferences.weights);
  const [scoringPreset, setScoringPreset] = useState<'ds_ml_preset' | 'legacy_baseline'>(
    profile.preferences.scoring_preset || 'ds_ml_preset',
  );
  const [relatedRoles, setRelatedRoles] = useState<string[]>(profile.preferences.related_roles || []);
  const [excludedKeywordsCsv, setExcludedKeywordsCsv] = useState<string>(
    (profile.preferences.excluded_title_keywords || []).join(', '),
  );
  const [presetPreview, setPresetPreview] = useState<Record<string, unknown> | null>(null);
  const [tiers, setTiers] = useState(profile.preferences.geo_priority_tiers);
  const [synonyms, setSynonyms] = useState(profile.preferences.role_synonyms?.join(', ') || '');
  const [available, setAvailable] = useState(profile.available_from || '');
  const [repos, setRepos] = useState<Awaited<ReturnType<typeof api.previewGitHub>>>([]);
  const [extra, setExtra] = useState({
    auth: profile.authorized_countries.join(', '),
    period: profile.preferences.salary_period,
    types: profile.preferences.employment_types.join(', '),
    modes: profile.preferences.work_modes.join(', '),
    maxYears: profile.preferences.experience_max_years,
    stretch: profile.preferences.include_stretch_roles,
  });
  const csv = (value: string) =>
    value
      .split(',')
      .map((v) => v.trim())
      .filter(Boolean);
  const [form, setForm] = useState({
    full_name: profile.full_name,
    email: profile.email,
    phone: profile.phone,
    headline: profile.headline,
    summary: profile.summary,
    city: profile.city,
    state: profile.state,
    country: profile.country,
    notice_period_days: profile.notice_period_days ?? '',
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
  const [conflicts, setConflicts] = useState<string[]>([]);
  const [geoPresets, setGeoPresets] = useState<{
    home_city: string;
    radius_km: number;
    india_nearby_cities: Array<Record<string, unknown>>;
    india_remote_hubs: string[];
    international_markets: Record<string, { label: string; cities: string[] }>;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>('');
  const [error, setError] = useState<string>('');
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [selectedMarketCities, setSelectedMarketCities] = useState<string[]>([]);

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
      notice_period_days: p.notice_period_days ?? '',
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
    setRepos([]);
    setWeights(p.preferences.weights);
    setScoringPreset(p.preferences.scoring_preset || 'ds_ml_preset');
    setRelatedRoles(p.preferences.related_roles || []);
    setExcludedKeywordsCsv((p.preferences.excluded_title_keywords || []).join(', '));
    setTiers(p.preferences.geo_priority_tiers);
    setSynonyms(p.preferences.role_synonyms.join(', '));
    setAvailable(p.available_from || '');
    setExtra({
      auth: p.authorized_countries.join(', '),
      period: p.preferences.salary_period,
      types: p.preferences.employment_types.join(', '),
      modes: p.preferences.work_modes.join(', '),
      maxYears: p.preferences.experience_max_years,
      stretch: p.preferences.include_stretch_roles,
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
      setConflicts((parsed.conflict_warnings as string[]) || []);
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
        experience_months_verified: Number(
          parsed.experience_months_employment_only ?? prev.experience_months_verified,
        ),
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
          verified_by_user: true,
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
          verified_by_user: true,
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
          verified_by_user: true,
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
          verified_by_user: true,
        })),
      ];
      for (const cert of (parsed.certifications || []) as SkillEvidenceItem[])
        mapped.push({ ...cert, category: 'certification', location: '', verified_by_user: true });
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
          verified_by_user: true,
        });
      }
      setEvidence(mapped);
      setMessage(
        `Parsed ${rv.original_filename}. Review separated sections below and click Confirm & Save.`,
      );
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
        available_from: available,
        full_name: form.full_name,
        email: form.email,
        phone: form.phone,
        headline: form.headline,
        summary: form.summary,
        city: form.city,
        state: form.state,
        country: form.country,
        notice_period_days: form.notice_period_days === '' ? null : Number(form.notice_period_days),
        authorized_countries: csv(extra.auth),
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
        role_synonyms: csv(synonyms),
        related_roles: relatedRoles,
        excluded_title_keywords: csv(excludedKeywordsCsv),
        scoring_preset: scoringPreset,
        geo_priority_tiers: tiers,
        weights,
        salary_period: extra.period,
        employment_types: csv(extra.types),
        work_modes: csv(extra.modes),
        include_stretch_roles: extra.stretch,
        experience_max_years: extra.maxYears,
        target_roles: form.target_roles_csv
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        mumbai_radius_km: Number(form.mumbai_radius_km) || 45,
        salary_min: form.salary_min === '' ? null : Number(form.salary_min),
        salary_currency: form.salary_currency,
      };

      let updated: ProfileData;
      if (pendingResume && confirm) {
        updated = await api.confirmResume({
          resume_version_id: pendingResume.id,
          profile: profilePayload,
          skill_evidence: evidence,
          preferences: preferencesPayload,
        });
        setPendingResume(null);
        setConflicts([]);
      } else {
        updated = await api.updateProfile({
          ...profilePayload,
          skill_evidence: confirm ? evidence : evidence.map((row) => ({ ...row, verified_by_user: false })),
          preferences: preferencesPayload,
        });
      }
      onUpdated(updated);
      if (confirm) await api.runMatching();
      await onReloadAll();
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

  const handleDelete = () => {
    setDeleteDialogOpen(true);
  };

  const executeDelete = async () => {
    setDeleteDialogOpen(false);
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
            <strong>Synthetic 6-Month Test Profile Active:</strong> This is sample fixture data for safe
            evaluation — delete the sample profile before importing your own résumé.
          </span>
        </div>
      )}
      {conflicts.length > 0 && (
        <div className="banner banner-warn" role="alert">
          <div>
            <strong>Profile / CV Conflict Warning:</strong>
            <ul style={{ margin: '4px 0 0 18px' }}>
              {conflicts.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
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
            <h2 id="upload-heading" className="card-title">
              1. Résumé Upload & Quick Actions
            </h2>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.88rem' }}>
              Accepts PDF, DOCX, TXT, or Markdown (≤10 MB). Stored privately on this machine — never
              committed to Git.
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
                className="file-input"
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
            <input
              id="full-name"
              value={form.full_name}
              onChange={(e) => setForm({ ...form, full_name: e.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="email">Email</label>
            <input
              id="email"
              value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="phone">Phone</label>
            <input
              id="phone"
              value={form.phone}
              onChange={(e) => setForm({ ...form, phone: e.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="city">City</label>
            <input
              id="city"
              value={form.city}
              onChange={(e) => setForm({ ...form, city: e.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="country">Country</label>
            <input
              id="country"
              value={form.country}
              onChange={(e) => setForm({ ...form, country: e.target.value })}
            />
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
            <input
              id="github-url"
              value={form.github}
              onChange={(e) => setForm({ ...form, github: e.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="notice-days">Notice Period (Days)</label>
            <input
              id="notice-days"
              type="number"
              min={0}
              value={form.notice_period_days}
              onChange={(e) => setForm({ ...form, notice_period_days: e.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="salary-min">
              Min Expected Salary ({form.salary_currency} / {extra.period})
            </label>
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
          <div className="field">
            <label htmlFor="scoring-preset">Scoring Preset</label>
            <select
              id="scoring-preset"
              value={scoringPreset}
              onChange={(e) => {
                const next = e.target.value as 'ds_ml_preset' | 'legacy_baseline';
                setScoringPreset(next);
                setWeights(
                  next === 'ds_ml_preset'
                    ? { skills: 0.3, experience: 0.25, portfolio: 0.2, alignment: 0.15, freshness_employer: 0.1 }
                    : { skills: 0.3, experience: 0.25, location: 0.2, portfolio: 0.15, alignment: 0.1 },
                );
              }}
            >
              <option value="ds_ml_preset">DS/ML Full-Time Preset (30/25/20/15/10)</option>
              <option value="legacy_baseline">Legacy Location-Weighted Baseline</option>
            </select>
          </div>
        </div>
        <div style={{ marginTop: 12 }}>
          <strong style={{ fontSize: '0.86rem' }}>Separately Selectable Related Roles (optional)</strong>
          <div className="grid-3" style={{ marginTop: 6 }}>
            {(
              profile.preferences.available_related_roles || [
                'Applied ML Engineer',
                'AI Engineer',
                'Generative AI / LLM / RAG Engineer',
                'NLP Engineer',
                'Computer Vision Engineer',
                'Python ML Engineer',
                'Junior MLOps Engineer',
              ]
            ).map((roleName) => (
              <label className="check" key={roleName}>
                <input
                  type="checkbox"
                  checked={relatedRoles.includes(roleName)}
                  onChange={(e) =>
                    setRelatedRoles((prev) =>
                      e.target.checked
                        ? [...prev, roleName]
                        : prev.filter((x) => x !== roleName),
                    )
                  }
                />
                {roleName}
              </label>
            ))}
          </div>
        </div>
        <div className="grid-2" style={{ marginTop: 10 }}>
          <label className="field">
            Excluded title / role keywords (comma separated)
            <input
              value={excludedKeywordsCsv}
              onChange={(e) => setExcludedKeywordsCsv(e.target.value)}
            />
          </label>
          <div className="field" style={{ justifyContent: 'flex-end' }}>
            <button
              type="button"
              className="btn"
              onClick={async () => {
                try {
                  setPresetPreview(await api.previewPreset(scoringPreset, relatedRoles));
                } catch (err) {
                  setError(String(err));
                }
              }}
            >
              Preview Preset Impact
            </button>
          </div>
        </div>
        {presetPreview && (
          <p className="banner banner-info" style={{ marginTop: 8 }}>
            Current matching jobs: {String((presetPreview.current as Record<string, unknown>)?.matching_job_count ?? 0)}{' '}
            → Proposed ({scoringPreset}): {String((presetPreview.proposed as Record<string, unknown>)?.matching_job_count ?? 0)}{' '}
            out of {String(presetPreview.total_jobs_evaluated ?? 0)} indexed jobs.
          </p>
        )}
        <details style={{ marginTop: 14 }}>
          <summary>Search terms, location tiers & score weights</summary>
          <div className="grid-2 extended">
            <label className="field">
              Related role names
              <textarea rows={3} value={synonyms} onChange={(e) => setSynonyms(e.target.value)} />
            </label>
            <label className="field">
              Available from
              <input
                value={available}
                onChange={(e) => setAvailable(e.target.value)}
                placeholder="YYYY-MM-DD"
              />
            </label>
          </div>
          <div className="grid-3">
            {tiers?.map((t) => (
              <label className="check" key={t.tier}>
                <input
                  type="checkbox"
                  checked={t.enabled}
                  onChange={(e) =>
                    setTiers(
                      tiers.map((item) =>
                        item.tier === t.tier ? { ...item, enabled: e.target.checked } : item,
                      ),
                    )
                  }
                />
                {t.tier} · {t.label}
              </label>
            ))}
          </div>
          <div style={{ marginTop: 10, display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' }}>
            <button
              type="button"
              className="btn"
              onClick={async () => {
                try {
                  setGeoPresets(await api.getGeographyPresets());
                } catch (err) {
                  setError(String(err));
                }
              }}
            >
              Load 13-Market Suggested Cities
            </button>
            {geoPresets && (
              <span style={{ fontSize: '0.84rem', color: 'var(--text-muted)' }}>
                Home hub: {geoPresets.home_city} (within {geoPresets.radius_km} km) · India hubs:{' '}
                {geoPresets.india_remote_hubs.slice(0, 6).join(', ')} ·{' '}
                {Object.keys(geoPresets.international_markets).length} international markets loaded
              </span>
            )}
          </div>
          {geoPresets && (
            <div style={{ marginTop: 10 }}>
              <div style={{ marginBottom: 8 }}>
                <span style={{ fontSize: '0.82rem', fontWeight: 600, display: 'block', marginBottom: 4 }}>
                  India Hubs (click to set home city):
                </span>
                <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                  {geoPresets.india_remote_hubs.map((hub) => {
                    const active = form.city.trim().toLowerCase() === hub.toLowerCase();
                    return (
                      <button
                        key={hub}
                        type="button"
                        aria-pressed={active}
                        className={`chip-btn ${active ? 'selected' : ''}`}
                        onClick={() => {
                          setForm((prev) => ({ ...prev, city: hub }));
                          setTiers((prev) =>
                            prev.map((item) =>
                              item.tier === 3
                                ? { ...item, enabled: true }
                                : item,
                            ),
                          );
                          setMessage(`Home hub set to ${hub}. Save profile to persist.`);
                        }}
                      >
                        {hub}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="grid-3">
                {Object.entries(geoPresets.international_markets).map(([code, mkt]) => (
                  <div
                    key={code}
                    style={{
                      fontSize: '0.82rem',
                      padding: '8px',
                      border: '1px solid var(--border)',
                      borderRadius: '8px',
                    }}
                  >
                    <strong style={{ display: 'block', marginBottom: '6px' }}>{mkt.label}</strong>
                    <div style={{ display: 'flex', gap: '5px', flexWrap: 'wrap' }}>
                      {mkt.cities.map((cityName) => {
                        const selected = selectedMarketCities.includes(cityName);
                        return (
                          <button
                            key={cityName}
                            type="button"
                            aria-pressed={selected}
                            className={`chip-btn ${selected ? 'selected' : ''}`}
                            onClick={() => {
                              setSelectedMarketCities((prev) =>
                                prev.includes(cityName)
                                  ? prev.filter((c) => c !== cityName)
                                  : [...prev, cityName],
                              );
                              setTiers((prev) =>
                                prev.map((item) => {
                                  const labelLow = item.label.toLowerCase();
                                  const mktHead = mkt.label.toLowerCase().split(' ')[0];
                                  return labelLow.includes(mktHead) ||
                                    labelLow.includes(code.toLowerCase().replaceAll('_', ' '))
                                    ? { ...item, enabled: true }
                                    : item;
                                }),
                              );
                            }}
                          >
                            {cityName}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
              <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: 6 }}>
                Clicking an India hub sets your home city; international city chips highlight target regions
                without altering work-authorization declarations.
              </p>
            </div>
          )}
          <p>Weights are normalized to a total of 100%. They affect fit after eligibility checks.</p>
          <div className="grid-3">
            {Object.entries(weights || {}).map(([k, v]) => (
              <label className="field" key={k}>
                {k}
                <input
                  type="number"
                  min={0}
                  max={100}
                  step="0.01"
                  value={v}
                  onChange={(e) => setWeights({ ...weights, [k]: Number(e.target.value) })}
                />
              </label>
            ))}
          </div>
        </details>
        <div className="grid-3 extended">
          {(['headline', 'state', 'portfolio', 'visa_notes', 'salary_currency'] as const).map((k) => (
            <label className="field" key={k}>
              {k.replaceAll('_', ' ')}
              <input value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
            </label>
          ))}
          <label className="field">
            Summary
            <textarea
              rows={3}
              value={form.summary}
              onChange={(e) => setForm({ ...form, summary: e.target.value })}
            />
          </label>
          {(['auth', 'types', 'modes', 'period'] as const).map((k) => (
            <label className="field" key={k}>
              {
                {
                  auth: 'Authorized countries',
                  types: 'Job types',
                  modes: 'Work modes',
                  period: 'Salary period',
                }[k]
              }
              <input value={extra[k]} onChange={(e) => setExtra({ ...extra, [k]: e.target.value })} />
            </label>
          ))}
          <label className="field">
            Target experience ceiling (years)
            <input
              type="number"
              min="0"
              max="50"
              value={extra.maxYears}
              onChange={(e) => setExtra({ ...extra, maxYears: Number(e.target.value) })}
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={form.needs_sponsorship}
              onChange={(e) => setForm({ ...form, needs_sponsorship: e.target.checked })}
            />
            Needs visa sponsorship
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={extra.stretch}
              onChange={(e) => setExtra({ ...extra, stretch: e.target.checked })}
            />
            Include stretch roles
          </label>
        </div>
        {form.github && profile.source_mode !== 'sample_fixture' && (
          <>
            <button
              className="btn"
              onClick={async () => {
                try {
                  setRepos(await api.previewGitHub(form.github));
                  setMessage('Review public projects. Confirm only your own contributions.');
                } catch (e) {
                  setError(String(e));
                }
              }}
            >
              Read public repositories from GitHub
            </button>
            {repos.map((r) => {
              const safeRepoUrl = safeHref(r.evidence_url);
              return (
                <div className="actions" key={r.evidence_url}>
                  {safeRepoUrl ? (
                    <a href={safeRepoUrl} rel="noopener noreferrer" target="_blank">
                      {r.title}
                    </a>
                  ) : (
                    <span>{r.title}</span>
                  )}{' '}
                  {r.language} · {r.description}
                <button
                  className="btn"
                  disabled={evidence.some((e) => e.evidence_url === r.evidence_url)}
                  onClick={() =>
                    setEvidence([
                      ...evidence,
                      {
                        ...r,
                        category: 'project',
                        organization: '',
                        location: '',
                        skills: [],
                        start_date: '',
                        end_date: '',
                        is_current: false,
                        duration_months: 0,
                        verified_by_user: false,
                      },
                    ])
                  }
                >
                  Add as project for review
                </button>
              </div>
              );
            })}
          </>
        )}
      </section>

      <section className="card" aria-labelledby="evidence-heading">
        <div className="card-header">
          <div>
            <h2 id="evidence-heading" className="card-title">
              3. Experience and supporting evidence
            </h2>
            <p style={{ margin: '4px 0 0', color: 'var(--text-muted)', fontSize: '0.86rem' }}>
              CareerOS never merges academic projects or internships into full-time employment years.
            </p>
          </div>
          <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
            {(['education', 'skill', 'certification'] as const).map((cat) => (
              <button key={cat} className="btn" onClick={() => addEvidenceRow(cat)}>
                <Plus size={14} />
                {cat}
              </button>
            ))}
            <button type="button" className="btn" onClick={() => addEvidenceRow('employment')}>
              <Plus size={14} /> Employment
            </button>
            <button type="button" className="btn" onClick={() => addEvidenceRow('internship')}>
              <Plus size={14} /> Internship
            </button>
            <button type="button" className="btn" onClick={() => addEvidenceRow('project')}>
              <Plus size={14} /> Project
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => setEvidence((prev) => prev.map((ev) => ({ ...ev, verified_by_user: true })))}
            >
              Verify All
            </button>
          </div>
        </div>
        {evidence.length === 0 ? (
          <p style={{ color: 'var(--text-muted)' }}>
            No evidence entries yet. Upload a résumé or load the 6-month sample fixture.
          </p>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {evidence.map((ev, idx) => (
              <div key={`${ev.category}-${idx}`} className="evidence-row">
                <label className="check" style={{ fontSize: '0.82rem' }}>
                  <input
                    type="checkbox"
                    aria-label={`Verified ${idx + 1}`}
                    checked={ev.verified_by_user}
                    onChange={(e) =>
                      setEvidence((prev) =>
                        prev.map((row, i) =>
                          i === idx ? { ...row, verified_by_user: e.target.checked } : row,
                        ),
                      )
                    }
                  />
                  Verified
                </label>
                <span
                  className="badge badge-neutral"
                  style={{ textTransform: 'capitalize', justifyContent: 'center' }}
                >
                  {ev.category}
                </span>
                <input
                  aria-label={`Title ${idx + 1}`}
                  placeholder="Title / Role"
                  value={ev.title}
                  onChange={(e) =>
                    setEvidence((prev) =>
                      prev.map((row, i) => (i === idx ? { ...row, title: e.target.value } : row)),
                    )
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
                      prev.map((row, i) =>
                        i === idx ? { ...row, duration_months: Number(e.target.value) } : row,
                      ),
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
                <div className="grid-3 evidence-detail">
                  {(['start_date', 'end_date', 'evidence_url', 'description'] as const).map((k) => (
                    <label className="field" key={k}>
                      {k.replaceAll('_', ' ')}
                      <textarea
                        rows={k === 'description' ? 3 : 1}
                        value={ev[k]}
                        onChange={(e) =>
                          setEvidence((prev) =>
                            prev.map((r, i) => (i === idx ? { ...r, [k]: e.target.value } : r)),
                          )
                        }
                      />
                    </label>
                  ))}
                  <label className="field">
                    Skills (comma separated)
                    <input
                      value={ev.skills.join(',')}
                      onChange={(e) =>
                        setEvidence((prev) =>
                          prev.map((r, i) =>
                            i === idx ? { ...r, skills: e.target.value.split(',') } : r,
                          ),
                        )
                      }
                    />
                  </label>
                </div>
              </div>
            ))}
          </div>
        )}
        <div style={{ marginTop: '16px', display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
          <button type="button" className="btn" onClick={() => handleSave(false)} disabled={busy}>
            Save Draft
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => handleSave(true)}
            disabled={busy}
          >
            <CheckCircle2 size={16} />
            Confirm & Save Profile
          </button>
        </div>
      </section>
      <ConfirmDialog
        open={deleteDialogOpen}
        title="Delete Saved Profile"
        description="Delete your saved profile, uploaded resumes, and personal records from this local workspace? This cannot be undone."
        confirmLabel="Confirm Delete"
        tone="danger"
        onCancel={() => setDeleteDialogOpen(false)}
        onConfirm={executeDelete}
      />
    </div>
  );
};
