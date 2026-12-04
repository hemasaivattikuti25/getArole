import { apiClient } from "@/lib/api-client";
import { extractSkillStrings } from "@/lib/skills-utils";
import { Job } from "@/lib/types";

const SUPABASE_URL = (process.env.NEXT_PUBLIC_SUPABASE_URL || "").replace(/\/+$/, "");
const SUPABASE_ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || "";

export interface JobsQueryParams {
  query?: string;
  location?: string;
  city?: string;
  workplace_type?: string;
  limit?: number;
  offset?: number;
}

export function sanitizeJob(raw: unknown): Job {
  const job = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  return {
    id: String(job.id || `job-${Math.random().toString(36).slice(2, 9)}`),
    title: String(job.title || "Software Engineer"),
    company: String(job.company || "Direct Employer"),
    location:
      typeof job.location === "string"
        ? job.location
        : typeof job.city === "string"
          ? job.city
          : "Remote",
    city:
      typeof job.city === "string"
        ? job.city
        : typeof job.location === "string"
          ? job.location
          : "Remote",
    platform: typeof job.platform === "string" ? job.platform : "Direct",
    url: typeof job.url === "string" ? job.url : "",
    workplace_type: typeof job.workplace_type === "string" ? job.workplace_type : "Hybrid",
    employment_type: typeof job.employment_type === "string" ? job.employment_type : "Full-time",
    stipend_or_salary: typeof job.stipend_or_salary === "string" ? job.stipend_or_salary : null,
    description: typeof job.description === "string" ? job.description.trim() : "",
    skills: extractSkillStrings(job.skills),
    fit_score: typeof job.fit_score === "number" ? job.fit_score : null,
    date_posted: typeof job.created_at === "string" ? job.created_at : null,
    scraped_at: typeof job.created_at === "string" ? job.created_at : null,
  };
}

export const jobsApi = {
  async fetchJobs(params?: JobsQueryParams): Promise<Job[]> {
    let rawList: unknown[] = [];
    try {
      const res = await apiClient.get("/jobs", { params });
      const payload = res as { jobs?: unknown[]; data?: unknown[] } | unknown[] | null;
      if (Array.isArray(payload)) {
        rawList = payload;
      } else if (payload?.jobs && Array.isArray(payload.jobs)) {
        rawList = payload.jobs;
      } else if (payload?.data && Array.isArray(payload.data)) {
        rawList = payload.data;
      }
      return rawList.map(sanitizeJob);
    } catch {
      if (!SUPABASE_URL || !SUPABASE_ANON_KEY) {
        throw new Error("Unable to load job postings");
      }
      const supaUrl = `${SUPABASE_URL}/rest/v1/jobs?select=id,title,company,location,city,platform,url,workplace_type,employment_type,stipend_or_salary,description,skills,created_at&is_deleted=eq.false&order=created_at.desc&limit=${params?.limit || 150}`;
      const supaRes = await fetch(supaUrl, {
        headers: {
          apikey: SUPABASE_ANON_KEY,
          Authorization: `Bearer ${SUPABASE_ANON_KEY}`,
        },
      });
      if (!supaRes.ok) {
        throw new Error(`Unable to load job postings (HTTP ${supaRes.status})`);
      }
      const supaData = await supaRes.json();
      return Array.isArray(supaData) ? supaData.map(sanitizeJob) : [];
    }
  },
};
