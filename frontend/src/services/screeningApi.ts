import { apiClient } from "@/lib/api-client";

export interface DeepEvaluatePayload {
  resume_text: string;
  job_title: string;
  company: string;
  job_description: string;
  workplace_preference?: string;
  location_preference?: string;
}

export interface TailorPayload {
  resume_text: string;
  job_title: string;
  company: string;
  job_description: string;
  custom_instruction?: string;
}

export const screeningApi = {
  deepEvaluate: (payload: DeepEvaluatePayload) => apiClient.post("/ai/deep-evaluate", payload),
  tailorApplication: (payload: TailorPayload) =>
    apiClient.post("/ai/tailor-application-drafter-reviewer", payload),
  parseResume: (file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return apiClient.post("/parse-resume", formData, {
      headers: { "Content-Type": "multipart/form-data" },
    });
  },
};
