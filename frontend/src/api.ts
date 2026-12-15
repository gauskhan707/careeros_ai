import type {
  ApplicationData,
  CommunicationData,
  DailyBriefingData,
  JobItem,
  ProfileData,
  ResumeVersion,
  SystemStatus,
} from './types';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = window.localStorage.getItem('careeros_auth_token') || '';
  const headers = new Headers(init?.headers || {});
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    const body = await resp.text();
    let msg = `Request failed (${resp.status})`;
    try {
      const parsed = JSON.parse(body);
      if (parsed?.detail) msg = String(parsed.detail);
    } catch {
      if (body) msg = body;
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  getStatus: () => request<SystemStatus>('/api/system/status'),
  getAudit: () => request<Array<Record<string, unknown>>>('/api/system/audit?limit=50'),
  getProfile: () => request<ProfileData>('/api/profile'),
  updateProfile: (payload: Record<string, unknown>) =>
    request<ProfileData>('/api/profile', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  uploadResume: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<ResumeVersion>('/api/profile/resume/upload', {
      method: 'POST',
      body: form,
    });
  },
  confirmResume: (payload: Record<string, unknown>) =>
    request<ProfileData>('/api/profile/resume/confirm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  seedDemo: () =>
    request<{ profile_id: number; source_mode: string; seeded_demo_jobs: number }>(
      '/api/profile/demo-seed',
      { method: 'POST' },
    ),
  exportProfile: () => request<Record<string, unknown>>('/api/profile/export'),
  deleteProfile: (deleteDemoJobs = false) =>
    request<{ deleted: boolean }>(`/api/profile?delete_demo_jobs=${deleteDemoJobs}`, {
      method: 'DELETE',
    }),
  listJobs: (params: Record<string, string | number | boolean | undefined> = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== '') qs.set(k, String(v));
    });
    return request<{ total: number; limit: number; offset: number; items: JobItem[] }>(
      `/api/jobs?${qs.toString()}`,
    );
  },
  listSources: () => request<Array<Record<string, unknown>>>('/api/discovery/sources'),
  listDiscoveryRuns: () => request<Array<Record<string, unknown>>>('/api/discovery/runs?limit=10'),
  runDiscovery: (sourceKeys?: string[], maxPerSource = 12) =>
    request<{ task_run_id: number; status: string; summary: Record<string, unknown> }>(
      '/api/discovery/run',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source_keys: sourceKeys || null, max_per_source: maxPerSource }),
      },
    ),
  inspectUrl: (payload: Record<string, string>) =>
    request<Record<string, unknown>>('/api/discovery/inspect-url', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  updateSourceStatus: (sourceId: number, action: string, approvalId?: number) =>
    request<Record<string, unknown>>(`/api/discovery/sources/${sourceId}/status`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, approval_id: approvalId ?? null }),
    }),
  decideSourceApproval: (approvalId: number, approve = true) =>
    request<Record<string, unknown>>(
      `/api/discovery/sources/approvals/${approvalId}/decide?approve=${approve}`,
      { method: 'POST' },
    ),
  runMatching: () => request<Record<string, unknown>>('/api/matching/run', { method: 'POST' }),
  getMatchingMetrics: () => request<Record<string, unknown>>('/api/matching/metrics'),
  sendFeedback: (jobId: number, signal: string, reason = '') =>
    request<Record<string, unknown>>('/api/matching/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_canonical_id: jobId, signal, reason }),
    }),
  listApplications: () => request<ApplicationData[]>('/api/applications'),
  shortlistJob: (jobId: number, notes = '') =>
    request<{ id: number; status: string }>('/api/applications/shortlist', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_canonical_id: jobId, notes }),
    }),
  prepareApplication: (appId: number) =>
    request<Record<string, unknown>>(`/api/applications/${appId}/prepare`, { method: 'POST' }),
  saveAnswers: (appId: number, answers: Record<string, string>) =>
    request<Record<string, unknown>>(`/api/applications/${appId}/answers`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ answers, save_to_profile: true }),
    }),
  requestApproval: (appId: number, dryRun = true) =>
    request<Record<string, unknown>>(`/api/applications/${appId}/approval-request`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dry_run: dryRun }),
    }),
  decideApproval: (approvalId: number, approve: boolean, note = '') =>
    request<Record<string, unknown>>(`/api/applications/approvals/${approvalId}/decide`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approve, decision_note: note }),
    }),
  submitApplication: (
    appId: number,
    mode: 'dry_run' | 'manual_package' | 'authorized_api',
    approvalId?: number,
    note = '',
  ) =>
    request<Record<string, unknown>>(`/api/applications/${appId}/submit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        mode,
        approval_id: approvalId ?? null,
        manual_confirmation_note: note,
      }),
    }),
  updateApplicationStatus: (appId: number, statusVal: string) =>
    request<Record<string, unknown>>(`/api/applications/${appId}/status`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: statusVal }),
    }),
  listCommunications: () => request<CommunicationData[]>('/api/applications/communications'),
  ingestInboundComm: (payload: { subject: string; counterparty: string; body_text: string }) =>
    request<Record<string, unknown>>('/api/applications/communications/inbound', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  requestOutreachApproval: (
    appId: number,
    payload: { recipient: string; subject: string; body: string },
  ) =>
    request<Record<string, unknown>>(`/api/applications/${appId}/outreach/approval`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  sendOutreach: (commId: number, approvalId: number, dryRun = true) =>
    request<Record<string, unknown>>(
      `/api/applications/communications/${commId}/send?approval_id=${approvalId}&dry_run=${dryRun}`,
      { method: 'POST' },
    ),
  scheduleInterview: (appId: number, payload: { round_name: string; mode: string; meeting_link?: string }) =>
    request<Record<string, unknown>>(`/api/applications/${appId}/interviews`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  getBriefings: () => request<DailyBriefingData[]>('/api/ops/briefings').catch(() => [] as DailyBriefingData[]),
  getSchedulerStatus: () => request<Record<string, unknown>>('/api/ops/scheduler'),
  runDailyWindow: () =>
    request<Record<string, unknown>>('/api/ops/scheduler/run-window', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trigger: 'manual' }),
    }),
  createBackup: () => request<Record<string, unknown>>('/api/ops/backup', { method: 'POST' }),
  restoreBackup: (snapshot: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/ops/restore', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ snapshot }),
    }),
  getWeeklyInsights: () => request<Record<string, unknown>>('/api/ops/insights/weekly'),
};
