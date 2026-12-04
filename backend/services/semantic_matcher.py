"""Local ONNX FastEmbed Engine (BAAI/bge-small-en-v1.5, 384-d) and Cosine Job Ranker."""
import logging
import os
import re
import tempfile
from typing import Any, Dict, List

from fastembed import TextEmbedding
import numpy as np
import pymupdf as fitz

from core.config import settings
from core.telemetry import DEPENDENCY_ERRORS_TOTAL, EMBEDDING_FALLBACK_TOTAL
from domain.candidate import CandidateProfile
from domain.job import JobPosting

logger = logging.getLogger("sre.semantic_matcher")


class EmbeddingEngine:
    """Singleton local ONNX embedding engine (zero external embedding cost)."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            default_cache = os.path.join(tempfile.gettempdir(), "fastembed_cache")
            cache_dir = os.environ.get("FASTEMBED_CACHE_DIR", default_cache)
            try:
                cls._instance.model = TextEmbedding(
                    model_name=settings.EMBEDDING_MODEL_NAME,
                    cache_dir=cache_dir,
                )
                probe = list(cls._instance.model.embed(["probe"]))[0]
                assert len(probe) == 384, f"Dimension mismatch: expected 384, got {len(probe)}"
            except Exception as exc:
                DEPENDENCY_ERRORS_TOTAL.labels(
                    dependency="fastembed",
                    error_type=type(exc).__name__,
                ).inc()
                logger.warning(
                    f"[EmbeddingEngine] Custom cache/probe failed ({exc}), falling back to default init."
                )
                try:
                    cls._instance.model = TextEmbedding(model_name=settings.EMBEDDING_MODEL_NAME)
                except Exception as exc2:
                    logger.error(f"[EmbeddingEngine] Model init failure: {exc2}")
                    cls._instance.model = None
        return cls._instance

    def embed_texts(self, texts: List[str]) -> List[np.ndarray]:
        if not texts:
            return []
        if self.model is None:
            EMBEDDING_FALLBACK_TOTAL.labels(reason="model_unavailable").inc()
            return [np.zeros(384, dtype=np.float32) for _ in texts]
        try:
            return list(self.model.embed(texts))
        except Exception as exc:
            EMBEDDING_FALLBACK_TOTAL.labels(reason=type(exc).__name__).inc()
            logger.error(f"[EmbeddingEngine] embed_texts failure: {exc}")
            return [np.zeros(384, dtype=np.float32) for _ in texts]

    @staticmethod
    def compute_cosine_similarity(vec1: np.ndarray, vec2: np.ndarray) -> float:
        dot = np.dot(vec1, vec2)
        norm1 = np.linalg.norm(vec1)
        norm2 = np.linalg.norm(vec2)
        if norm1 == 0 or norm2 == 0:
            return 0.0
        return float(dot / (norm1 * norm2))

    @staticmethod
    def build_canonical_job_text(record: Dict[str, Any]) -> str:
        title = str(record.get("title", "")).strip()
        company = str(record.get("company", "")).strip()
        location = str(record.get("location", "India")).strip()
        workplace = str(record.get("workplace_type", "Onsite")).strip()
        employment = str(record.get("employment_type", "Full-Time")).strip()
        skills = record.get("skills", [])
        skills_str = ", ".join(skills) if isinstance(skills, list) else str(skills)
        desc = (record.get("description", "") or "").strip()[:600]
        return (
            f"Title: {title} | Company: {company} | Location: {location} | "
            f"Workplace: {workplace} | Type: {employment} | "
            f"Skills: {skills_str} | Overview: {desc}"
        )

    def embed_job_records(self, records: List[Dict[str, Any]], batch_size: int = 32) -> List[Dict[str, Any]]:
        if not records:
            return []
        if self.model is None:
            for rec in records:
                rec["embedding"] = None
            return records
        texts = [self.build_canonical_job_text(r) for r in records]
        try:
            for start in range(0, len(texts), batch_size):
                chunk_vecs = self.embed_texts(texts[start : start + batch_size])
                for offset, vec in enumerate(chunk_vecs):
                    records[start + offset]["embedding"] = [float(v) for v in vec]
        except Exception as exc:
            logger.error(f"[EmbeddingEngine] Batch embedding failed: {exc}")
            for rec in records:
                rec.setdefault("embedding", None)
        return records


EmbeddingService = EmbeddingEngine
embedding_service = EmbeddingEngine()


class CosineRanker:
    """Ranks job postings against a candidate resume using shared 384-d ONNX embeddings."""

    _SKILL_TAXONOMY = [
        "python", "java", "c++", "c#", "c", "rust", "golang", "go", "typescript", "javascript",
        "kotlin", "swift", "php", "ruby", "scala", "sql", "r", "dart", "bash", "shell",
        "react", "react.js", "next.js", "vue", "vue.js", "angular", "svelte", "react native",
        "flutter", "ios", "android", "tailwind css", "tailwind", "html5", "css3", "redux", "webpack", "vite",
        "fastapi", "flask", "django", "node.js", "express", "express.js", "spring boot", "spring",
        "asp.net", ".net", "nest.js", "graphql", "rest api", "restful apis", "grpc", "microservices",
        "pytorch", "tensorflow", "keras", "scikit-learn", "langchain", "llamaindex", "rag",
        "hugging face", "transformers", "nlp", "computer vision", "llm", "large language models",
        "pandas", "numpy", "apache spark", "spark", "kafka", "apache kafka", "airflow", "snowflake", "databricks",
        "postgresql", "postgres", "mysql", "mongodb", "redis", "cassandra", "dynamodb",
        "qdrant", "pinecone", "milvus", "chromadb", "pgvector", "elasticsearch", "supabase", "sqlite",
        "aws", "amazon web services", "gcp", "google cloud", "azure", "docker", "kubernetes", "k8s",
        "terraform", "ansible", "ci/cd", "github actions", "gitlab ci", "linux", "nginx", "prometheus", "grafana",
        "distributed systems", "high availability", "system design", "zero-trust", "jwt", "oauth",
        "cybersecurity", "rbac", "agile", "scrum", "git", "unit testing",
    ]

    def __init__(self, engine: EmbeddingEngine = embedding_service) -> None:
        self.engine = engine

    @staticmethod
    def extract_text_from_pdf(pdf_path: str) -> str:
        if not os.path.exists(pdf_path):
            raise FileNotFoundError(f"Resume PDF not found at: {pdf_path}")
        with fitz.open(pdf_path) as doc:
            return "\n".join(page.get_text() for page in doc).strip()

    def parse_profile(self, pdf_path: str) -> CandidateProfile:
        text = self.extract_text_from_pdf(pdf_path)
        lower_text = text.lower()
        extracted_skills = []
        for s in self._SKILL_TAXONOMY:
            if s in ("c", "r"):
                pattern = rf"(?<![a-zA-Z0-9_#+]){s}(?![a-zA-Z0-9_#+])"
            elif s in ("c++", "c#", ".net"):
                pattern = rf"(?<![a-zA-Z0-9_]){re.escape(s)}(?![a-zA-Z0-9_])"
            else:
                pattern = rf"(?<![a-zA-Z0-9_]){re.escape(s)}(?![a-zA-Z0-9_])"
            if re.search(pattern, lower_text):
                extracted_skills.append(s)
        return CandidateProfile(name="Candidate", skills=sorted(set(extracted_skills)), raw_text=text)

    def compute_similarity(self, vec1: np.ndarray, vec2: np.ndarray) -> float:
        return self.engine.compute_cosine_similarity(vec1, vec2)

    def rank_jobs_by_fit(self, resume_text: str, jobs: List[JobPosting]) -> List[JobPosting]:
        if not jobs:
            return []
        safe_resume = (resume_text or "").strip()[:4000] or "Software Engineer"
        resume_emb = self.engine.embed_texts([safe_resume])[0]
        job_texts = [f"{j.title} at {j.company}. Location: {j.location}. {j.description}"[:1000] for j in jobs]
        job_embs = self.engine.embed_texts(job_texts)

        lower_resume = (resume_text or "").lower()
        tech_keywords = [
            "python", "fastapi", "django", "react", "next.js", "sql", "postgresql",
            "mongodb", "docker", "aws", "qdrant", "rag", "onnx", "linux", "git", "jwt", "kubernetes",
        ]
        resume_words = set(re.findall(r"\b[a-zA-Z0-9_\-\.]+\b", lower_resume))

        ranked: List[JobPosting] = []
        for idx, job in enumerate(jobs):
            sim = self.compute_similarity(resume_emb, job_embs[idx])
            fit_pct = round(max(0.0, min(100.0, ((sim - 0.3) / 0.6) * 100)), 1)
            job_words = set(re.findall(r"\b[a-zA-Z0-9_\-\.]+\b", f"{job.title} {job.description}".lower()))
            job.fit_score = fit_pct
            job.matched_skills = [k for k in tech_keywords if k in job_words and k in resume_words]
            job.missing_skills = [k for k in tech_keywords if k in job_words and k not in resume_words]
            ranked.append(job)

        ranked.sort(key=lambda x: x.fit_score or 0.0, reverse=True)
        return ranked


ResumeMatcher = CosineRanker
