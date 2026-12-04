/**
 * Validates external URLs to allow only http(s) protocols and block XSS schemes.
 */
export function safeExternalUrl(raw?: string | null): string {
  if (!raw || typeof raw !== "string") return "#";
  const trimmed = raw.trim();
  if (!trimmed) return "#";

  const normalized = /^https?:\/\//i.test(trimmed)
    ? trimmed
    : /^[a-z0-9.-]+\.[a-z]{2,}/i.test(trimmed) && !trimmed.includes(":")
      ? `https://${trimmed}`
      : trimmed;

  try {
    const parsed = new URL(normalized);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.toString();
    }
  } catch {
    return "#";
  }
  return "#";
}
