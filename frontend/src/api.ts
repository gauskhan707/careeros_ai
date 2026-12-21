import type {
  ApplicationData,
  CommunicationData,
  DailyBriefingData,
  JobItem,
  OAuthConnectionData,
  ProfileData,
  ResumeVersion,
  SystemStatus,
} from './types';

export class LockedWorkspace extends Error {}

async function authorizedFetch(path: string, init?: RequestInit) {
  const token = window.sessionStorage.getItem('careeros_auth_token') || '';
  const headers = new Headers(init?.headers || {});
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const resp = await fetch(path, { ...init, headers, redirect: 'error' });
  if (resp.status === 401) {
    if ((sessionStorage.getItem('careeros_auth_token') || '') === token) {
      sessionStorage.removeItem('careeros_auth_token');
      window.dispatchEvent(new CustomEvent('careeros-locked', { detail: Boolean(token) }));
    }
    throw new LockedWorkspace('Unlock your workspace to continue.');
  }
  return resp;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await authorizedFetch(path, init);
  if (!resp.ok) {
    const body = await resp.text();
    let msg = `Request failed (${resp.status})`;
    try {
      const parsed = JSON.parse(body);
      if (parsed?.detail) msg = String(parsed.detail);
    } catch {
      if (body && !body.trimStart().startsWith('<')) msg = body.slice(0, 250);
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

function post<T>(path: string, body: unknown, method = 'POST') {
  return request<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}
export const api = {
  previewGitHub: (url: string) =>
    post<Array<{ title: string; description: string; language: string; evidence_url: string }>>(
      '/api/integrations/github',
      { url },
    ),
  previewGoogle: (service: 'gmail' | 'calendar') =>
    post<Array<Record<string, string>>>('/api/integrations/google/' + service, { confirm_read: true }),
  configureScheduler: (
    enabled: boolean,
    notifications: boolean,
    schedule: Record<string, string> = {},
  ) => post<Record<string, unknown>>('/api/ops/scheduler', { enabled, notifications, ...schedule }, 'PUT'),
  proposeBoard: (url: string) => post('/api/discovery/boards', { url }),
  cancelRun: (id: number) => post('/api/discovery/runs/' + id + '/cancel', {}),
  download: async (app: number, id: number, name: string, format: 'binary' | 'txt' = 'binary') => {
    const url =
      format === 'txt'
        ? `/api/applications/${app}/artifacts/${id}/download?format=txt`
        : `/api/applications/${app}/artifacts/${id}/download`;
    const response = await authorizedFetch(url);
    if (!response.ok) throw new Error('File unavailable or changed. Prepare a new package.');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await response.blob());
    link.download =
      format === 'txt' ? `${name}.txt` : name + (name.endsWith('docx') ? '.docx' : '.pdf');
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  },
  editArtifact: (appId: number, artifactId: number, contentText: string) =>
    post<Record<string, unknown>>(
      `/api/applications/${appId}/artifacts/${artifactId}/edit`,
      { content_text: contentText },
      'PUT',
    ),
  reconcileSubmission: (
    appId: number,
    outcome: 'confirmed_submitted' | 'confirmed_not_submitted',
    note: string,
    externalReference = '',
  ) =>
    post<Record<string, unknown>>(`/api/applications/${appId}/reconcile`, {
      outcome,
      note,
      external_reference: externalReference,
    }),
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
  getGeographyPresets: () =>
    request<{ markets: Record<string, { country_code: string; cities: string[] }> }>(
      '/api/discovery/geography/presets',
    ),
  listSourceInventory: (role = 'Data Scientist', city = 'Mumbai') =>
    request<{ total: number; items: Array<Record<string, unknown>> }>(
      `/api/discovery/inventory?role=${encodeURIComponent(role)}&city=${encodeURIComponent(city)}`,
    ),
  previewDiscoveryPlan: (workflowScope = 'india') =>
    request<{
      workflow_scope: string;
      workflow_enabled: boolean;
      selected_cities: string[];
      next_batch_cities: string[];
      city_mode: 'local_priority' | 'suggestions' | 'remote' | 'all_paused';
      paused_cities?: string[];
      yield_weighted?: boolean;
      city_yield_scores?: Record<string, number>;
      city_aliases?: Record<string, string[]>;
      active_sources_planned: string[];
      source_yield_metrics?: Array<{
        adapter_key: string;
        yield_count: number;
        health_score: number;
        avg_latency_ms: number;
      }>;
      skipped_sources: Array<{ adapter_key: string; reason: string }>;
      estimated_free_api_calls: number;
      current_budget: Record<string, unknown>;
    }>(`/api/discovery/plan/preview?workflow_scope=${encodeURIComponent(workflowScope)}`),
  listDiscoveryRuns: () => request<Array<Record<string, unknown>>>('/api/discovery/runs?limit=10'),
  getDiscoveryBudgets: () => request<Record<string, unknown>>('/api/discovery/budgets'),
  runDiscovery: (
    sourceKeys?: string[],
    maxPerSource = 12,
    workflowScope: 'all' | 'india' | 'international' | 'remote_worldwide' = 'all',
  ) =>
    request<{ task_run_id: number | null; status: string; workflow_scope?: string; summary: Record<string, unknown> }>(
      '/api/discovery/run',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_keys: sourceKeys || null,
          max_per_source: maxPerSource,
          workflow_scope: workflowScope,
        }),
      },
    ),
  searchIndiaShortlist: (
    role: string,
    location: string,
    approvalId?: number,
    options?: { maxResults?: number; page?: number; transientOnly?: boolean },
  ) =>
    post<{
      approval_id?: number;
      request_count?: number;
      maximum_usd?: number;
      provider?: string;
      credits?: number | null;
      max_results_per_query?: number;
      status?: string;
      transient_only?: boolean;
      boards?: Array<{
        name: string;
        status: string;
        diagnostics?: Record<string, number>;
        leads: Array<{ title: string; url: string; canonical_url?: string; summary: string; is_generic_page?: boolean }>;
      }>;
      settlement?: Record<string, number>;
      funnel?: Record<string, unknown>;
      persisted?: { transient_only?: boolean; created_count: number; deduped_count: number; skipped_generic_pages: number; persisted_lead_ids: number[] };
      budget?: Record<string, unknown>;
    }>('/api/discovery/india-shortlist/search', {
      role,
      location,
      approval_id: approvalId,
      ...(options?.maxResults ? { max_results: options.maxResults } : {}),
      ...(options?.page && options.page > 1 ? { page: options.page } : {}),
      ...(options?.transientOnly ? { transient_only: true } : {}),
    }),
  previewPreset: (scoringPreset: string, relatedRoles?: string[]) =>
    post<Record<string, unknown>>('/api/profile/preset/preview', {
      scoring_preset: scoringPreset,
      related_roles: relatedRoles,
    }),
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
  saveAnswers: (appId: number, answers: Record<string, string>, reuse = false) =>
    request<Record<string, unknown>>(`/api/applications/${appId}/answers`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ answers, save_to_profile: reuse }),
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
  updateApplicationStatus: (appId: number, statusVal: string, note = '') =>
    request<Record<string, unknown>>(`/api/applications/${appId}/status`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: statusVal, note }),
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
  scheduleInterview: (
    appId: number,
    payload: {
      round_name: string;
      mode: string;
      scheduled_at?: string;
      meeting_link?: string;
      is_practice?: boolean;
      source_timezone?: string;
    },
  ) =>
    request<Record<string, unknown>>(`/api/applications/${appId}/interviews`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  relinkCommunication: (commId: number, applicationId: number | null, undo = false) =>
    post<Record<string, unknown>>(`/api/applications/communications/${commId}/relink`, {
      application_id: applicationId,
      undo,
    }),
  draftReply: (commId: number) =>
    post<Record<string, unknown>>(`/api/applications/communications/${commId}/draft-reply`, {}),
  importGoogleDesktopClient: (file: File) =>
    request<{ configured: boolean }>('/api/integrations/google/oauth/desktop-client', {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream', 'X-CareerOS-Client-Import': 'desktop' },
      body: file,
    }),
  verifyGmailConnection: (connectionId: number) =>
    post<{ verified: boolean }>('/api/integrations/google/gmail/verify', {
      connection_id: connectionId,
      confirm_read: true,
    }),
  getGoogleOAuthStatus: () =>
    request<{
      google_client_configured: boolean;
      web_client_required: boolean;
      redirect_uri: string;
      scope_options: Record<string, { service: string; scopes: string[]; tradeoff_note: string }>;
      connections: OAuthConnectionData[];
    }>('/api/integrations/google/oauth/status'),
  startGoogleOAuth: (scopeMode: 'gmail_metadata' | 'gmail_readonly' | 'calendar_readonly') =>
    post<Record<string, unknown>>('/api/integrations/google/oauth/start', { scope_mode: scopeMode }),
  pauseGoogleOAuth: (connId: number, paused: boolean) =>
    post<Record<string, unknown>>(`/api/integrations/google/oauth/${connId}/pause`, { paused }),
  revokeGoogleOAuth: (connId: number, deleteRecord = false) =>
    request<Record<string, unknown>>(
      deleteRecord
        ? `/api/integrations/google/oauth/${connId}`
        : `/api/integrations/google/oauth/${connId}/revoke`,
      { method: deleteRecord ? 'DELETE' : 'POST' },
    ),
  syncGmailConnection: (connectionId: number) =>
    post<Record<string, unknown>>('/api/integrations/google/gmail/sync', {
      connection_id: connectionId,
      confirm_read: true,
    }),
  syncCalendarConnection: (connectionId: number) =>
    post<Record<string, unknown>>('/api/integrations/google/calendar/sync', {
      connection_id: connectionId,
      confirm_read: true,
    }),
  getBriefings: () => request<DailyBriefingData[]>('/api/ops/briefings'),
  getSchedulerStatus: () => request<Record<string, unknown>>('/api/ops/scheduler'),
  runDailyWindow: () =>
    request<Record<string, unknown>>('/api/ops/scheduler/run-window', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trigger: 'manual' }),
    }),
  createBackup: () => request<Record<string, unknown>>('/api/ops/backup', { method: 'POST' }),
  createFullBackup: () =>
    request<{ filename: string; bytes: number; manifest: Record<string, unknown> }>(
      '/api/ops/backup/full',
      { method: 'POST' },
    ),
  downloadFullBackup: async (filename: string) => {
    const resp = await authorizedFetch(`/api/ops/backup/full/${encodeURIComponent(filename)}/download`);
    if (!resp.ok) throw new Error('Full backup archive unavailable');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await resp.blob());
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  },
  restoreFullArchive: (file: File) => {
    const body = new FormData();
    body.append('file', file);
    return request<Record<string, unknown>>('/api/ops/restore-full', { method: 'POST', body });
  },
  pauseScheduler: () => post<Record<string, unknown>>('/api/ops/scheduler/pause', {}),
  resumeScheduler: () => post<Record<string, unknown>>('/api/ops/scheduler/resume', {}),
  killSwitch: () => post<Record<string, unknown>>('/api/ops/scheduler/kill-switch', {}),
  restoreEncrypted: (file: File) => {
    const body = new FormData();
    body.append('file', file);
    return request<Record<string, unknown>>('/api/ops/restore-archive', { method: 'POST', body });
  },
  restoreBackup: (snapshot: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/ops/restore', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ snapshot }),
    }),
  getWeeklyInsights: () => request<Record<string, unknown>>('/api/ops/insights/weekly'),
  getFeatures: () =>
    request<{
      daily_decision_brief: boolean;
      learning_loop: boolean;
      interview_brief: boolean;
    }>('/api/ops/features'),
  updateFeatures: (payload: {
    daily_decision_brief?: boolean;
    learning_loop?: boolean;
    interview_brief?: boolean;
  }) => post<Record<string, boolean>>('/api/ops/features', payload, 'PUT'),
  getDecisionBrief: () => request<Record<string, unknown>>('/api/ops/decision-brief'),
  actDecisionBrief: (jobId: number, action: 'snooze' | 'reject' | 'undo') =>
    post<Record<string, unknown>>('/api/ops/decision-brief/action', {
      job_canonical_id: jobId,
      action,
    }),
  getLearningSuggestion: () => request<Record<string, unknown>>('/api/matching/learning/suggestion'),
  applyLearningWeights: (weights?: Record<string, number>) =>
    post<Record<string, unknown>>('/api/matching/learning/apply', { weights: weights ?? null }),
  resetLearningWeights: () => post<Record<string, unknown>>('/api/matching/learning/reset', {}),
  getTraceableInterviewBrief: (interviewId: number) =>
    request<Record<string, unknown>>(`/api/applications/interviews/${interviewId}/brief`),
};
