/**
 * Surface the server's rule message instead of a generic client error.
 *
 * The generated client throws ApiError whose `message` is generic
 * ("Something went wrong") while the actionable backend `detail` sits in
 * `error.body.detail` (audit issue 104: publish refusals showed only
 * "ApiError: Something went wrong"). FastAPI validation errors carry an
 * array of {msg} entries; rule errors carry a plain string.
 */
export function apiErrorMessage(error: unknown): string {
  const body = (error as { body?: unknown } | null)?.body
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === "string" && detail.trim()) return detail
  if (Array.isArray(detail)) {
    const messages = detail
      .map((entry) =>
        typeof entry === "object" && entry !== null && "msg" in entry
          ? String((entry as { msg: unknown }).msg)
          : null,
      )
      .filter((message): message is string => Boolean(message))
    if (messages.length) return messages.join("; ")
  }
  if (error instanceof Error && error.message && error.name !== "ApiError") {
    return error.message
  }
  return "The server refused the request without giving a reason."
}
