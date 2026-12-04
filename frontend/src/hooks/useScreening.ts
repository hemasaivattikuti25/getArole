import { useState } from "react";
import { DeepEvaluatePayload, screeningApi, TailorPayload } from "@/services/screeningApi";

export function useScreening() {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const evaluate = async (payload: DeepEvaluatePayload) => {
    setLoading(true);
    setError(null);
    try {
      return await screeningApi.deepEvaluate(payload);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Evaluation failed";
      setError(msg);
      throw err;
    } finally {
      setLoading(false);
    }
  };

  const tailor = async (payload: TailorPayload) => {
    setLoading(true);
    setError(null);
    try {
      return await screeningApi.tailorApplication(payload);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Tailoring failed";
      setError(msg);
      throw err;
    } finally {
      setLoading(false);
    }
  };

  return { evaluate, tailor, loading, error };
}
