"""5-Dimensional AI Candidate Screening & Two-Pass Drafter-Reviewer Evaluation Service."""
from typing import List, Tuple

from domain.evaluation import CandidateScreeningReport, FitRubricScore
from infrastructure.llm.nvidia_nim_client import _parse_clamped_score, get_llm_service
from services.resume_service import get_resume_parser_service
from services.semantic_matcher import embedding_service


class EvaluationService:
    """Combines local 384-d cosine similarity with 70B neural rubric scoring."""

    @staticmethod
    def screen_single_resume(
        pdf_path: str,
        file_name: str,
        job_description: str,
        job_title: str = "Software Engineer",
        company: str = "Target Company",
    ) -> CandidateScreeningReport:
        candidate = get_resume_parser_service().parse_candidate_profile(pdf_path)

        jd_emb = embedding_service.embed_texts([job_description[:1500]])[0]
        res_emb = embedding_service.embed_texts([candidate.raw_text[:1500]])[0]
        similarity = embedding_service.compute_cosine_similarity(jd_emb, res_emb)
        vector_score = round(max(1.0, min(10.0, ((similarity - 0.25) / 0.65) * 10)), 1)

        llm_service = get_llm_service()
        llm_eval = llm_service.evaluate_candidate_match(
            resume_text=candidate.raw_text,
            job_title=job_title,
            company=company,
            job_description=job_description,
        )

        llm_score = _parse_clamped_score(llm_eval.get("score_10"), vector_score, 0.0, 10.0)
        final_score = _parse_clamped_score(0.4 * vector_score + 0.6 * llm_score, vector_score, 0.0, 10.0)

        verdict = str(llm_eval.get("verdict") or "Review")
        if "shortlist" in verdict.lower():
            verdict = "Shortlisted ✅"
        elif "reject" in verdict.lower() or "unmatch" in verdict.lower():
            verdict = "Unmatched ❌"
        else:
            verdict = "Review / Follow-up ⚠️"

        rubric_raw = llm_eval.get("rubric_breakdown") or {}
        if not isinstance(rubric_raw, dict):
            rubric_raw = {}
        skills_m = _parse_clamped_score(rubric_raw.get("skills_match", rubric_raw.get("technical_skills")), final_score, 0.0, 10.0)
        exp_m = _parse_clamped_score(rubric_raw.get("experience_alignment", rubric_raw.get("experience_relevance")), final_score, 0.0, 10.0)
        cult_m = _parse_clamped_score(rubric_raw.get("culture_workplace_fit", rubric_raw.get("domain_knowledge")), final_score, 0.0, 10.0)
        loc_m = _parse_clamped_score(rubric_raw.get("location_synergy", rubric_raw.get("prerequisites_met")), final_score, 0.0, 10.0)
        growth_m = _parse_clamped_score(rubric_raw.get("career_growth"), final_score, 0.0, 10.0)

        rubric = FitRubricScore(
            technical_skills=skills_m,
            experience_depth=exp_m,
            prerequisite_coverage=loc_m,
            skills_match=skills_m,
            experience_alignment=exp_m,
            culture_workplace_fit=cult_m,
            location_synergy=loc_m,
            career_growth=growth_m,
        )
        match_5d_dict = {
            "skills_match": skills_m,
            "experience_alignment": exp_m,
            "culture_workplace_fit": cult_m,
            "location_synergy": loc_m,
            "career_growth": growth_m,
        }

        return CandidateScreeningReport(
            candidate_name=candidate.name if candidate.name != "Candidate" else file_name.replace(".pdf", ""),
            file_name=file_name,
            score_10=final_score,
            verdict=verdict,
            rubric_breakdown=rubric,
            match_5d=match_5d_dict,
            strengths=llm_eval.get("strengths", candidate.skills[:4]),
            missing_skills=llm_eval.get("missing_skills", []),
            improvement_roadmap=llm_eval.get("improvement_roadmap", [
                "Quantify technical deliverables in previous roles",
                f"Highlight expertise in {', '.join(llm_eval.get('missing_skills', ['core tools'])[:2])}",
            ]),
            justification=llm_eval.get(
                "justification",
                f"Calibrated match score: {final_score}/10 based on candidate background and job requirements.",
            ),
            extracted_skills=candidate.skills,
            raw_summary=candidate.raw_text[:300] + "...",
        )

    @staticmethod
    def screen_bulk_resumes(
        pdf_tuples: List[Tuple[str, str]],
        job_description: str,
        job_title: str = "Software Engineer",
        company: str = "Target Company",
    ) -> List[CandidateScreeningReport]:
        reports = [
            EvaluationService.screen_single_resume(path, name, job_description, job_title, company)
            for path, name in pdf_tuples
        ]
        reports.sort(key=lambda r: r.score_10, reverse=True)
        return reports


ScreeningService = EvaluationService
