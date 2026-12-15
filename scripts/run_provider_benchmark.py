"""Reproducible Phase 7 Provider Coverage & Matching Quality Benchmark."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "backend"))

from careeros.agents.discovery.adapters import build_adapter_registry  # noqa: E402
from careeros.agents.discovery.base import DiscoveryQuery  # noqa: E402
from careeros.agents.discovery.normalizer import normalize_candidate  # noqa: E402
from careeros.agents.discovery.persistence import upsert_normalized_job  # noqa: E402
from careeros.agents.discovery.workers import ensure_default_sources  # noqa: E402
from careeros.agents.matching.engine import run_matching_for_active_profile  # noqa: E402
from careeros.config import get_settings  # noqa: E402
from careeros.db.base import Base, get_session_factory, reset_db_engine  # noqa: E402
from careeros.db.models import (  # noqa: E402
    EligibilityAssessment,
    JobCanonical,
    JobSourceEvidence,
    MatchAssessment,
)
from careeros.services.profile_service import seed_sample_profile_and_demo_jobs  # noqa: E402


async def run_benchmark() -> dict:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db_path = Path(tmp) / "benchmark.db"
        settings = get_settings()
        settings.data_dir = Path(tmp) / "data"
        settings.ensure_directories()
        engine = reset_db_engine(f"sqlite:///{db_path.as_posix()}")
        try:
            Base.metadata.create_all(bind=engine)
            return await _run_benchmark_inner()
        finally:
            engine.dispose()


async def _run_benchmark_inner() -> dict:

        factory = get_session_factory()
        with factory() as db:
            seed_sample_profile_and_demo_jobs(db)
            # Clear demo jobs so benchmark measures ONLY live providers
            db.query(JobCanonical).filter(JobCanonical.is_demo.is_(True)).delete()
            db.commit()

            sources = ensure_default_sources(db)
            registry = build_adapter_registry()
            query = DiscoveryQuery(
                target_roles=["Data Scientist", "Data Analyst", "ML Engineer", "AI Engineer", "Generative AI"],
                role_synonyms=["Junior Data Scientist", "LLM Engineer", "RAG Engineer"],
                max_per_source=25,
            )

            import httpx

            provider_stats: list[dict] = []
            async with httpx.AsyncClient() as client:
                for src in sources:
                    if src.adapter_key not in registry or src.access_method == "disabled_restricted":
                        continue
                    if src.requires_credentials and not src.credentials_configured:
                        provider_stats.append(
                            {
                                "source": src.adapter_key,
                                "status": "blocked_no_credentials",
                                "fetched": 0,
                                "unique_new": 0,
                                "duplicates": 0,
                                "india_geo": 0,
                                "junior_friendly": 0,
                                "missing_posted_at": 0,
                                "missing_salary": 0,
                                "latency_ms": 0,
                                "cost_usd": 0.0,
                            }
                        )
                        continue

                    res = await registry[src.adapter_key].fetch_jobs(client, query)
                    new_cnt = 0
                    dup_cnt = 0
                    india_cnt = 0
                    junior_cnt = 0
                    missing_date = 0
                    missing_sal = 0

                    if res.status == "success":
                        for cand in res.candidates:
                            norm = normalize_candidate(cand)
                            if norm.geo_tier in {1, 3, 4, 5, 6, 7, 8} or norm.remote_scope == "global_remote_india_eligible":
                                india_cnt += 1
                            if norm.experience_min_years is None or norm.experience_min_years <= 2.0:
                                junior_cnt += 1
                            if norm.posted_at is None:
                                missing_date += 1
                            if not norm.salary_known:
                                missing_sal += 1
                            _, created = upsert_normalized_job(
                                db, source=src, provider_run_id=None, cand=cand, norm=norm
                            )
                            if created:
                                new_cnt += 1
                            else:
                                dup_cnt += 1
                        db.commit()

                    provider_stats.append(
                        {
                            "source": src.adapter_key,
                            "status": res.status,
                            "http_status": res.http_status,
                            "fetched": len(res.candidates),
                            "unique_new": new_cnt,
                            "duplicates": dup_cnt,
                            "india_eligible_geo": india_cnt,
                            "junior_friendly": junior_cnt,
                            "missing_posted_at": missing_date,
                            "missing_salary": missing_sal,
                            "latency_ms": res.duration_ms,
                            "cost_usd": res.cost_usd,
                            "error": res.error_message,
                        }
                    )

            match_summary = run_matching_for_active_profile(db)
            total_canonical = db.query(JobCanonical).count()
            total_evidence = db.query(JobSourceEvidence).count()
            verified_open = db.query(JobCanonical).filter(JobCanonical.verification_status == "verified_open").count()
            probably_open = db.query(JobCanonical).filter(JobCanonical.verification_status == "probably_open").count()

            # Compute Top-20 recommended sample inspection metrics (eligible/potentially_eligible prioritized by geo tier)
            matches = (
                db.query(MatchAssessment, JobCanonical, EligibilityAssessment)
                .join(JobCanonical, MatchAssessment.job_canonical_id == JobCanonical.id)
                .join(EligibilityAssessment, MatchAssessment.eligibility_id == EligibilityAssessment.id)
                .all()
            )
            elig_rank = {"eligible": 0, "potentially_eligible": 1, "unknown": 2, "ineligible": 3}
            matches.sort(
                key=lambda row: (
                    1 if row[2].status == "ineligible" else 0,
                    elig_rank.get(row[2].status, 2),
                    row[1].geo_tier,
                    -row[0].overall_score,
                )
            )
            top20 = [
                {
                    "title": j.canonical_title,
                    "employer": j.employer_name,
                    "geo_tier": j.geo_tier,
                    "location": j.location_raw,
                    "remote_scope": j.remote_scope,
                    "eligibility": e.status,
                    "stretch": e.is_stretch_role,
                    "score": m.overall_score,
                    "verification": j.verification_status,
                }
                for m, j, e in matches[:20]
            ]

            return {
                "provider_stats": provider_stats,
                "canonical_jobs_total": total_canonical,
                "source_evidence_total": total_evidence,
                "duplicate_rate": round((total_evidence - total_canonical) / max(1, total_evidence), 3),
                "verified_open_count": verified_open,
                "probably_open_count": probably_open,
                "matching_summary": match_summary,
                "top20_sample": top20,
            }


if __name__ == "__main__":
    result = asyncio.run(run_benchmark())
    print(json.dumps(result, indent=2, default=str))
