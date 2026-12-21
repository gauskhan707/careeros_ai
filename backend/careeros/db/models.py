"""Canonical versioned SQLAlchemy ORM models for all CareerOS AI entities."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from careeros.db.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


DEFAULT_GEO_PRIORITY_TIERS = [
    {
        "tier": 1,
        "key": "remote_india",
        "label": "Remote India (work remotely from India)",
        "enabled": True,
    },
    {
        "tier": 2,
        "key": "international_remote_india_eligible",
        "label": "International Remote (explicitly India-eligible)",
        "enabled": True,
    },
    {"tier": 3, "key": "mumbai", "label": "Mumbai (incl. Navi Mumbai & Thane)", "enabled": True},
    {"tier": 4, "key": "pune", "label": "Pune", "enabled": True},
    {"tier": 5, "key": "hyderabad", "label": "Hyderabad", "enabled": True},
    {"tier": 6, "key": "bangalore", "label": "Bangalore / Bengaluru", "enabled": True},
    {"tier": 7, "key": "delhi_ncr", "label": "Delhi NCR (Delhi, Gurugram, Noida)", "enabled": True},
    {"tier": 8, "key": "other_india", "label": "Other Indian Cities", "enabled": True},
    {
        "tier": 9,
        "key": "international_relocation",
        "label": "International Relocation & Visa-Sponsored",
        "enabled": True,
    },
]

DEFAULT_MATCH_WEIGHTS = {
    "skills": 0.30,
    "experience": 0.25,
    "location": 0.20,
    "portfolio": 0.15,
    "alignment": 0.10,
}

DS_ML_MATCH_WEIGHTS = {
    "skills": 0.30,
    "experience": 0.25,
    "portfolio": 0.20,
    "alignment": 0.15,
    "freshness_employer": 0.10,
}

RELATED_ROLE_OPTIONS = [
    "Applied ML Engineer",
    "AI Engineer",
    "Generative AI / LLM / RAG Engineer",
    "NLP Engineer",
    "Computer Vision Engineer",
    "Python ML Engineer",
    "Junior MLOps Engineer",
]

DEFAULT_EXCLUDED_TITLE_KEYWORDS = [
    "analyst",
    "bi",
    "business intelligence",
    "mis",
    "reporting",
    "intern",
    "internship",
    "unpaid",
    "freelance",
    "contract",
    "part-time",
    "senior",
    "sr",
    "lead",
    "staff",
    "principal",
    "director",
    "architect",
    "manager",
]


class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    email: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    phone: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    headline: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    city: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    state: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    country: Mapped[str] = mapped_column(String(120), default="India", nullable=False)
    authorized_countries_json: Mapped[list[str]] = mapped_column(
        JSON, default=lambda: ["India"], nullable=False
    )
    needs_sponsorship: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    visa_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    notice_period_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    available_from: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    links_json: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
    experience_months_verified: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_mode: Mapped[str] = mapped_column(
        String(32), default="live", nullable=False
    )  # live | sample_fixture
    confirmed_by_user_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    preferences: Mapped[Preference | None] = relationship(
        back_populates="profile", cascade="all, delete-orphan", uselist=False
    )
    resume_versions: Mapped[list[ResumeVersion]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )
    skill_evidence: Mapped[list[SkillEvidence]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )
    applications: Mapped[list[Application]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )
    saved_answers: Mapped[list[SavedAnswer]] = relationship(
        back_populates="profile", cascade="all, delete-orphan"
    )


class Preference(Base):
    __tablename__ = "preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    target_roles_json: Mapped[list[str]] = mapped_column(
        JSON,
        default=lambda: [
            "Data Scientist",
            "ML Engineer",
        ],
        nullable=False,
    )
    related_roles_json: Mapped[list[str]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
    )
    role_synonyms_json: Mapped[list[str]] = mapped_column(
        JSON,
        default=lambda: [
            "Junior Data Scientist",
            "Data Scientist I",
            "Graduate Data Scientist",
            "Fresher Data Scientist",
            "Junior ML Engineer",
            "Associate ML Engineer",
            "Machine Learning Engineer",
        ],
        nullable=False,
    )
    experience_min_years: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    experience_max_years: Mapped[float] = mapped_column(Float, default=2.0, nullable=False)
    include_stretch_roles: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    employment_types_json: Mapped[list[str]] = mapped_column(
        JSON,
        default=lambda: ["full_time"],
        nullable=False,
    )
    excluded_title_keywords_json: Mapped[list[str]] = mapped_column(
        JSON,
        default=lambda: list(DEFAULT_EXCLUDED_TITLE_KEYWORDS),
        nullable=False,
    )
    work_modes_json: Mapped[list[str]] = mapped_column(
        JSON,
        default=lambda: ["remote", "hybrid", "onsite"],
        nullable=False,
    )
    geo_priority_tiers_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=lambda: list(DEFAULT_GEO_PRIORITY_TIERS), nullable=False
    )
    search_cities_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    mumbai_radius_km: Mapped[int] = mapped_column(Integer, default=45, nullable=False)
    salary_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_currency: Mapped[str] = mapped_column(String(16), default="INR", nullable=False)
    salary_period: Mapped[str] = mapped_column(String(24), default="annual", nullable=False)
    scoring_preset: Mapped[str] = mapped_column(
        String(32), default="ds_ml_preset", nullable=False
    )
    weights_json: Mapped[dict[str, float]] = mapped_column(
        JSON, default=lambda: dict(DS_ML_MATCH_WEIGHTS), nullable=False
    )
    cron_discovery: Mapped[str] = mapped_column(String(64), default="0 6 * * *", nullable=False)
    cron_briefing: Mapped[str] = mapped_column(String(64), default="0 8 * * *", nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    scheduler_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    missed_run_policy: Mapped[str] = mapped_column(
        String(32), default="run_once_on_startup", nullable=False
    )
    dry_run_default: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    profile: Mapped[Profile] = relationship(back_populates="preferences")


class ResumeVersion(Base):
    __tablename__ = "resume_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    label: Mapped[str] = mapped_column(String(160), default="Master Resume", nullable=False)
    is_master: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(
        String(120), default="application/octet-stream", nullable=False
    )
    stored_path: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    parsed_facts_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    confirmed_facts_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="parsed", nullable=False
    )  # uploaded | parsed | confirmed
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    profile: Mapped[Profile] = relationship(back_populates="resume_versions")


class SkillEvidence(Base):
    __tablename__ = "skill_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resume_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    # Strictly separated categories: employment | internship | project | education | certification | skill
    category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    organization: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    location: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    start_date: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    end_date: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    duration_months: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    skills_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    evidence_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    verified_by_user: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    profile: Mapped[Profile] = relationship(back_populates="skill_evidence")


class Employer(Base):
    __tablename__ = "employers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canonical_name: Mapped[str] = mapped_column(String(240), nullable=False)
    normalized_slug: Mapped[str] = mapped_column(
        String(240), unique=True, nullable=False, index=True
    )
    website_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    careers_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    ats_platform: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    ats_slug: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    company_size: Mapped[str] = mapped_column(String(64), default="unknown", nullable=False)
    industry: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    headquarters: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    india_presence: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    intel_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    adapter_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    regions_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    capabilities_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    access_method: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="active", nullable=False
    )  # active | disabled | quarantined | error
    requires_credentials: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    credentials_configured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    cost_per_call_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    rate_limit_rpm: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    attribution_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    terms_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    retention_allowed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_successful_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    health_score: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    avg_latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    yield_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    approved_by_user: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class TaskRun(Base):
    __tablename__ = "task_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    trigger: Mapped[str] = mapped_column(
        String(32), default="manual", nullable=False
    )  # manual | scheduled | recovery
    window_key: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    workflow_scope: Mapped[str] = mapped_column(String(32), default="all", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False, index=True)
    lease_owner: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    checkpoint_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)


class ProviderRun(Base):
    __tablename__ = "provider_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("task_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    query_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="running", nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_new: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    items_deduped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    funnel_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)


class JobRaw(Base):
    __tablename__ = "jobs_raw"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("provider_runs.id", ondelete="SET NULL"), nullable=True
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str] = mapped_column(String(240), nullable=False, index=True)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    retention_allowed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class JobCanonical(Base):
    __tablename__ = "jobs_canonical"
    __table_args__ = (Index("ix_jobs_canonical_geo_status", "geo_tier", "verification_status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    employer_id: Mapped[int | None] = mapped_column(
        ForeignKey("employers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    employer_name: Mapped[str] = mapped_column(String(240), nullable=False)
    canonical_title: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    normalized_role_family: Mapped[str] = mapped_column(
        String(120), default="other", nullable=False
    )
    requisition_id: Mapped[str] = mapped_column(String(160), default="", nullable=False, index=True)
    canonical_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    official_apply_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    location_raw: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    city: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    state: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    country: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    geo_tier: Mapped[int] = mapped_column(Integer, default=8, nullable=False, index=True)
    work_mode: Mapped[str] = mapped_column(
        String(32), default="unknown", nullable=False
    )  # remote|hybrid|onsite|unknown
    remote_scope: Mapped[str] = mapped_column(String(64), default="unknown", nullable=False)
    remote_restrictions_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    employment_type: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    experience_min_years: Mapped[float | None] = mapped_column(Float, nullable=True)
    experience_max_years: Mapped[float | None] = mapped_column(Float, nullable=True)
    experience_strict: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    salary_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_currency: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    salary_period: Mapped[str] = mapped_column(String(24), default="", nullable=False)
    salary_known: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    required_skills_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    preferred_skills_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    required_degree: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    degree_strict: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    description_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    description_sanitized: Mapped[str] = mapped_column(Text, default="", nullable=False)
    injection_flags_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    is_lead: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    retention_mode: Mapped[str] = mapped_column(String(32), default="full", nullable=False)
    legal_eligibility_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    content_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    dedup_fingerprint: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    source_evidences: Mapped[list[JobSourceEvidence]] = relationship(
        back_populates="job_canonical", cascade="all, delete-orphan"
    )


class JobSourceEvidence(Base):
    __tablename__ = "job_source_evidence"
    __table_args__ = (
        UniqueConstraint(
            "job_canonical_id", "source_id", "external_id", name="uq_job_source_external"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_canonical_id: Mapped[int] = mapped_column(
        ForeignKey("jobs_canonical.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_raw_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs_raw.id", ondelete="SET NULL"), nullable=True
    )
    external_id: Mapped[str] = mapped_column(String(240), nullable=False)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    apply_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    attribution_text: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    raw_snippet: Mapped[str] = mapped_column(Text, default="", nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    job_canonical: Mapped[JobCanonical] = relationship(back_populates="source_evidences")


class EligibilityAssessment(Base):
    __tablename__ = "eligibility_assessments"
    __table_args__ = (
        UniqueConstraint("job_canonical_id", "profile_id", name="uq_elig_job_profile"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_canonical_id: Mapped[int] = mapped_column(
        ForeignKey("jobs_canonical.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True
    )  # eligible|potentially_eligible|unknown|ineligible
    is_stretch_role: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mandatory_checks_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    missing_requirements_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    uncertain_fields_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class MatchAssessment(Base):
    __tablename__ = "match_assessments"
    __table_args__ = (
        UniqueConstraint("job_canonical_id", "profile_id", name="uq_match_job_profile"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_canonical_id: Mapped[int] = mapped_column(
        ForeignKey("jobs_canonical.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    profile_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    eligibility_id: Mapped[int] = mapped_column(
        ForeignKey("eligibility_assessments.id", ondelete="CASCADE"), nullable=False
    )
    score_version: Mapped[str] = mapped_column(String(32), default="heuristic-v1", nullable=False)
    overall_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, index=True)
    skills_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    experience_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    location_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    portfolio_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    alignment_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    freshness_employer_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    weights_json: Mapped[dict[str, float]] = mapped_column(JSON, default=dict, nullable=False)
    matched_skills_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    skill_gaps_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    evidence_citations_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    strongest_evidence: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    biggest_blocker: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    salary_uncertainty_note: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    employer_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    learning_recommendations_json: Mapped[list[str]] = mapped_column(
        JSON, default=list, nullable=False
    )
    interview_topics_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    next_action: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("profile_id", "job_canonical_id", name="uq_application_profile_job"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_canonical_id: Mapped[int] = mapped_column(
        ForeignKey("jobs_canonical.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(32), default="discovered", nullable=False, index=True
    )
    submission_mode: Mapped[str] = mapped_column(
        String(32), default="manual_package", nullable=False
    )
    tailored_resume_artifact_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cover_letter_artifact_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    screening_answers_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    outreach_draft: Mapped[str] = mapped_column(Text, default="", nullable=False)
    unknown_questions_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    receipt_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    claims_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verification_report_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    manual_confirmation_source: Mapped[str] = mapped_column(
        String(32), default="none", nullable=False
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status_change_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    profile: Mapped[Profile] = relationship(back_populates="applications")
    submission_attempts: Mapped[list[SubmissionAttempt]] = relationship(
        back_populates="application", cascade="all, delete-orphan"
    )


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), nullable=True, index=True
    )
    job_canonical_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs_canonical.id", ondelete="SET NULL"), nullable=True
    )
    artifact_type: Mapped[str] = mapped_column(String(64), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source_facts_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    diff_from_master_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    ats_readability_report_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class DocumentCopy(Base):
    """Encrypted copy kept alongside its owner on hosted PostgreSQL."""

    __tablename__ = "document_copies"
    __table_args__ = (
        CheckConstraint("(resume_id IS NULL) <> (artifact_id IS NULL)", name="one_document_owner"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    resume_id: Mapped[int | None] = mapped_column(
        ForeignKey("resume_versions.id", ondelete="CASCADE"), unique=True
    )
    artifact_id: Mapped[int | None] = mapped_column(
        ForeignKey("artifacts.id", ondelete="CASCADE"), unique=True
    )
    encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class SearchGeography(Base):
    __tablename__ = "search_geography"

    profile_id: Mapped[int] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    overrides: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class WorkspaceSettings(Base):
    __tablename__ = "workspace_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    feature_flags: Mapped[dict[str, bool]] = mapped_column(JSON, nullable=False)


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), nullable=True, index=True
    )
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_destination: Mapped[str] = mapped_column(String(1000), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_hashes_json: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    nonce: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str] = mapped_column(Text, default="", nullable=False)


class Communication(Base):
    __tablename__ = "communications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True, index=True
    )
    previous_application_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    direction: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    counterparty: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    body_sanitized: Mapped[str] = mapped_column(Text, default="", nullable=False)
    snippet: Mapped[str] = mapped_column(Text, default="", nullable=False)
    external_thread_id: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    external_message_id: Mapped[str] = mapped_column(
        String(160), default="", nullable=False, index=True
    )
    classification: Mapped[str] = mapped_column(
        String(64), default="unclassified", nullable=False, index=True
    )
    classification_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    linkage_method: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    is_unread: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    approval_id: Mapped[int | None] = mapped_column(
        ForeignKey("approvals.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Interview(Base):
    __tablename__ = "interviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    round_name: Mapped[str] = mapped_column(String(160), nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    scheduled_at_ist: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=45, nullable=False)
    mode: Mapped[str] = mapped_column(String(64), default="video", nullable=False)
    meeting_link: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    is_practice: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    invite_status: Mapped[str] = mapped_column(String(32), default="unconfirmed", nullable=False)
    calendar_event_id: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    source_communication_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prep_brief_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    mock_questions_json: Mapped[list[dict[str, str]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    reminder_sent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    outcome_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="scheduled", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    entity_id: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), default="info", nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_canonical_id: Mapped[int] = mapped_column(
        ForeignKey("jobs_canonical.id", ondelete="CASCADE"), nullable=False, index=True
    )
    match_assessment_id: Mapped[int | None] = mapped_column(
        ForeignKey("match_assessments.id", ondelete="SET NULL"), nullable=True
    )
    signal: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    expected_eligibility: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class Budget(Base):
    __tablename__ = "budgets"
    __table_args__ = (UniqueConstraint("period_key", "scope", name="uq_budget_period_scope"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    period_key: Mapped[str] = mapped_column(String(32), nullable=False)
    scope: Mapped[str] = mapped_column(String(80), nullable=False)
    limit_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    spent_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    limit_calls: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    used_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    currency: Mapped[str] = mapped_column(String(16), default="USD", nullable=False)
    unit_kind: Mapped[str] = mapped_column(String(24), default="mixed", nullable=False)
    resets_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class SavedAnswer(Base):
    __tablename__ = "saved_answers"
    __table_args__ = (UniqueConstraint("profile_id", "question_key", name="uq_saved_answer_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_key: Mapped[str] = mapped_column(String(120), nullable=False)
    question_prompt: Mapped[str] = mapped_column(String(300), nullable=False)
    answer_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_unknown: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sensitivity: Mapped[str] = mapped_column(
        String(32), default="normal", nullable=False
    )  # normal | sensitive
    verified_by_user: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    profile: Mapped[Profile] = relationship(back_populates="saved_answers")


class DailyBriefing(Base):
    __tablename__ = "daily_briefings"
    __table_args__ = (
        UniqueConstraint("profile_id", "briefing_date", name="uq_briefing_profile_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    briefing_date: Mapped[str] = mapped_column(String(16), nullable=False)  # YYYY-MM-DD in IST
    task_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("task_runs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="ready", nullable=False)
    summary_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    highlights_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    partial_warnings_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    notified_job_ids_json: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class RunLease(Base):
    __tablename__ = "run_leases"
    name: Mapped[str] = mapped_column(String(80), primary_key=True)
    owner: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RequestLog(Base):
    __tablename__ = "request_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(80), index=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(24), default="attempted", nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    credits_used: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    workflow_scope: Mapped[str] = mapped_column(String(32), default="all", nullable=False)
    task_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SubmissionAttempt(Base):
    """Durable submission attempt ledger enforcing single-flight & ambiguous outcome tracking."""

    __tablename__ = "submission_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    approval_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    connector_key: Mapped[str] = mapped_column(String(64), default="dry_run", nullable=False)
    submission_mode: Mapped[str] = mapped_column(String(32), default="dry_run", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    attempt_status: Mapped[str] = mapped_column(
        String(32), default="pending", nullable=False, index=True
    )
    dry_run: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    target_url: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    external_reference: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    request_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    response_payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    application: Mapped[Application] = relationship(back_populates="submission_attempts")


class OAuthConnection(Base):
    """First-party desktop OAuth PKCE connection store with encrypted secrets and sync cursor."""

    __tablename__ = "oauth_connections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[int] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), default="google", nullable=False, index=True)
    service: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    account_email: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    scope_mode: Mapped[str] = mapped_column(String(64), nullable=False)
    scopes_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    state_token: Mapped[str] = mapped_column(String(128), default="", nullable=False, index=True)
    pkce_verifier_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    access_token_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    refresh_token_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    history_id: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    sync_resume_enc: Mapped[str] = mapped_column(Text, default="", nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    sync_paused: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
