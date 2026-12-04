import { apiClient } from "@/lib/api-client";

export const profileApi = {
  getProfile: () => apiClient.get("/user/profile"),
  saveProfile: (payload: Record<string, unknown>) => apiClient.post("/user/profile", payload),
  getPreferences: () => apiClient.get("/user/preferences"),
  savePreferences: (payload: Record<string, unknown>) => apiClient.post("/user/preferences", payload),
  getResume: () => apiClient.get("/user/resume"),
  saveResume: (payload: Record<string, unknown>) => apiClient.post("/user/resume", payload),
  deleteAccount: () => apiClient.delete("/user/account"),
};
