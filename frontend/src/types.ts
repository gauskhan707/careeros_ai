export interface SkillEvidenceItem {
  id?: number;
  category: 'employment' | 'internship' | 'project' | 'education' | 'certification' | 'skill';
  title: string;
  organization: string;
  location: string;
  start_date: string;
  end_date: string;
  is_current: boolean;
  duration_months: number;
  description: string;
  skills: string[];
  evidence_url: string;
  verified_by_user: boolean;
}

export interface GeoTierConfig {
  tier: number;
  key: string;
  label: string;
  enabled: boolean;
}

export interface PreferencesData {
  id: number;
  profile_id: number;
  target_roles: string[];
  related_roles?: string[];
  available_related_roles?: string[];
  role_synonyms: string[];
  experience_min_years: number;
  experience_max_years: number;
  include_stretch_roles: boolean;
  employment_types: string[];
  excluded_title_keywords?: string[];
  work_modes: string[];
  geo_priority_tiers: GeoTierConfig[];
  search_cities: string[];
  paused_search_cities?: string[];
  city_aliases?: Record<string, string[]>;
  mumbai_radius_km: number;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string;
  salary_period: string;
  scoring_preset?: 'ds_ml_preset' | 'legacy_baseline';
  weights: Record<string, number>;
  cron_discovery: string;
  cron_briefing: string;
  timezone: string;
  scheduler_enabled: boolean;
  notifications_enabled: boolean;
  missed_run_policy: 'run_once_on_startup' | 'skip_until_next_window';
  dry_run_default: boolean;
}

export interface ResumeVersion {
  id: number;
  version_number: number;
  label: string;
  is_master: boolean;
  original_filename: string;
  file_hash_sha256: string;
  status: string;
  parsed_facts: Record<string, unknown>;
  created_at: string;
}

export interface ProfileData {
  id: number;
  version: number;
  full_name: string;
  email: string;
  phone: string;
  headline: string;
  summary: string;
  city: string;
  state: string;
  country: string;
  authorized_countries: string[];
  needs_sponsorship: boolean;
  visa_notes: string;
  notice_period_days: number | null;
  available_from: string;
  links: Record<string, string>;
  experience_months_verified: number;
  source_mode: 'live' | 'sample_fixture';
  confirmed_by_user_at: string | null;
  preferences: PreferencesData;
  skill_evidence: SkillEvidenceItem[];
  resumes: ResumeVersion[];
}

export interface JobSourceCitation {
  source_name: string;
  source_url: string;
  apply_url: string;
  attribution_text: string;
  verified_at: string | null;
}

export interface EligibilityData {
  status: 'eligible' | 'potentially_eligible' | 'unknown' | 'ineligible';
  is_stretch_role: boolean;
  mandatory_checks: Array<{
    constraint: string;
    outcome: string;
    strictness: string;
    evidence_quote: string;
    source_url?: string;
    timestamp?: string;
  }>;
  missing_requirements: string[];
  uncertain_fields: string[];
}

export interface MatchData {
  score_version: string;
  overall_score: number;
  skills_score: number;
  experience_score: number;
  location_score: number;
  portfolio_score: number;
  alignment_score: number;
  freshness_employer_score?: number;
  strongest_evidence?: string;
  biggest_blocker?: string;
  matched_skills: string[];
  skill_gaps: string[];
  evidence_citations: Array<{ claim: string; source: string }>;
  salary_uncertainty_note: string;
  learning_recommendations: string[];
  interview_topics: string[];
  next_action: string;
}

export interface JobItem {
  id: number;
  employer_name: string;
  canonical_title: string;
  normalized_role_family: string;
  requisition_id: string;
  canonical_url: string;
  official_apply_url: string;
  location_raw: string;
  city: string;
  country: string;
  geo_tier: number;
  work_mode: string;
  remote_scope: string;
  remote_restrictions_text: string;
  employment_type: string;
  experience_min_years: number | null;
  experience_max_years: number | null;
  experience_strict: boolean;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string;
  salary_period: string;
  salary_known: boolean;
  required_skills: string[];
  preferred_skills: string[];
  description_sanitized: string;
  injection_flags: string[];
  verification_status: string;
  posted_at: string | null;
  verified_at: string | null;
  is_demo: boolean;
  is_lead?: boolean;
  retention_mode?: string;
  legal_eligibility?: Record<string, { status?: string; evidence?: string }>;
  sources: JobSourceCitation[];
  eligibility: EligibilityData | null;
  match: MatchData | null;
}

export interface SystemStatus {
  jobs_only?: boolean;
  status: string;
  version: string;
  environment: string;
  database_dialect: string;
  dry_run_default: boolean;
  scheduler_enabled: boolean;
  timezone: string;
  monthly_budget_usd: number;
  capabilities: Record<string, boolean>;
  active_profile_id: number | null;
  active_profile_mode: string | null;
  counts: Record<string, number>;
}

export interface ArtifactData {
  id: number;
  artifact_type: string;
  sha256: string;
  content_text: string;
  diff_from_master: Array<{ added_lines: number; removed_lines: number; unified_diff_preview: string }>;
  source_facts: Array<Record<string, unknown>>;
  ats_readability_report: Record<string, unknown>;
  created_at: string;
}

export interface ApprovalData {
  id: number;
  action_type: string;
  target_destination: string;
  payload_hash: string;
  status: string;
  dry_run: boolean;
  expires_at: string;
  created_at: string;
}

export interface InterviewData {
  id: number;
  round_name: string;
  scheduled_at: string | null;
  source_timezone?: string;
  scheduled_at_ist?: string;
  mode: string;
  is_practice?: boolean;
  invite_status?: string;
  calendar_event_id?: string;
  source_communication_id?: number | null;
  prep_brief: Record<string, unknown>;
  mock_questions: Array<{ question: string; focus: string }>;
  status: string;
}

export interface SubmissionAttemptData {
  id: number;
  approval_id: number | null;
  connector_key: string;
  submission_mode: string;
  attempt_status: string;
  dry_run: boolean;
  external_reference: string;
  error_message: string;
  started_at: string;
  completed_at: string | null;
}

export interface ApplicationData {
  id: number;
  job_canonical_id: number;
  job_title: string;
  employer_name: string;
  official_apply_url: string;
  verification_status?: string;
  is_demo: boolean;
  status: string;
  submission_mode: string;
  claims_verified?: boolean;
  verification_report?: Record<string, unknown>;
  manual_confirmation_source?: string;
  screening_answers: Record<string, string>;
  unknown_questions: Array<{ question_key: string; prompt: string; sensitivity: string }>;
  outreach_draft: string;
  receipt: Record<string, unknown>;
  submitted_at: string | null;
  notes: string;
  artifacts: ArtifactData[];
  approvals: ApprovalData[];
  interviews: InterviewData[];
  submission_attempts?: SubmissionAttemptData[];
}

export interface CommunicationData {
  id: number;
  application_id: number | null;
  previous_application_id?: number | null;
  channel: string;
  direction: string;
  subject: string;
  counterparty: string;
  body_sanitized: string;
  snippet?: string;
  external_message_id?: string;
  classification?: string;
  classification_confidence?: number;
  linkage_method?: string;
  is_unread?: boolean;
  approval_id: number | null;
  status: string;
  occurred_at: string;
}

export interface OAuthConnectionData {
  id: number;
  provider: string;
  service: string;
  account_email: string;
  scope_mode: string;
  scopes: string[];
  status: string;
  sync_paused: boolean;
  history_id: string;
  has_access_token: boolean;
  more_pending?: boolean;
  has_refresh_token: boolean;
  token_expires_at: string | null;
  last_synced_at: string | null;
  last_verified_at?: string | null;
  last_renewed_at?: string | null;
  last_sync_counts?: { fetched: number; ingested: number; deduped: number } | null;
  error_message: string;
}

export interface DailyBriefingData {
  id: number;
  briefing_date: string;
  status: string;
  summary_text: string;
  highlights: Record<string, unknown>;
  partial_warnings: string[];
  notified_job_ids: number[];
  created_at: string;
}

