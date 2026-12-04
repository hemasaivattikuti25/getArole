import { useCallback, useEffect, useState } from "react";
import { profileApi } from "@/services/profileApi";

export function useProfile() {
  const [profile, setProfile] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = (await profileApi.getProfile()) as unknown as Record<string, unknown>;
      setProfile(data || null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load profile");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    profileApi
      .getProfile()
      .then((data) => {
        if (active) setProfile((data as unknown as Record<string, unknown>) || null);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load profile");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  return { profile, loading, error, refresh };
}
