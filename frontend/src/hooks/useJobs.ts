import { useEffect, useState } from "react";
import { Job } from "@/lib/types";
import { jobsApi } from "@/services/jobsApi";

interface UseJobsOptions {
  locations?: string[];
  roles?: string[];
  experience?: string[];
  workplaceType?: string[];
}

function normalizeToken(val?: string | null): string {
  return (val || "").toLowerCase().replace(/[\s_-]+/g, "");
}

export function useJobs(options: UseJobsOptions = {}) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let isMounted = true;

    async function loadJobs() {
      try {
        setLoading(true);
        setError(null);
        const sanitized = await jobsApi.fetchJobs();

        if (!isMounted) return;

        let filtered = sanitized;

        if (options.locations?.length) {
          filtered = filtered.filter((j) =>
            options.locations!.some((loc) => {
              const l = loc.toLowerCase();
              return (
                (j.location || "").toLowerCase().includes(l) ||
                (j.city || "").toLowerCase().includes(l)
              );
            })
          );
        }

        if (options.roles?.length) {
          filtered = filtered.filter((j) =>
            options.roles!.some((role) => {
              const r = role.toLowerCase();
              return (
                (j.title || "").toLowerCase().includes(r) ||
                (j.description || "").toLowerCase().includes(r)
              );
            })
          );
        }

        if (options.workplaceType?.length) {
          filtered = filtered.filter((j) =>
            options.workplaceType!.some((wt) =>
              normalizeToken(j.workplace_type).includes(normalizeToken(wt))
            )
          );
        }

        if (options.experience?.length) {
          filtered = filtered.filter((j) => {
            const haystack = `${j.title || ""} ${j.employment_type || ""} ${j.description || ""}`.toLowerCase();
            return options.experience!.some((exp) => haystack.includes(exp.toLowerCase()));
          });
        }

        setJobs(filtered);
      } catch (err) {
        if (isMounted) {
          setJobs([]);
          setError(err instanceof Error ? err.message : "Failed to fetch job postings.");
        }
      } finally {
        if (isMounted) {
          setLoading(false);
        }
      }
    }

    loadJobs();
    return () => {
      isMounted = false;
    };
  }, [
    JSON.stringify(options.locations),
    JSON.stringify(options.roles),
    JSON.stringify(options.experience),
    JSON.stringify(options.workplaceType),
  ]);

  return { jobs, loading, error };
}
