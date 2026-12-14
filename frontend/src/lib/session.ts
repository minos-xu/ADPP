import type { QueryClient } from "@tanstack/react-query"

export function accessToken() {
  return localStorage.getItem("access_token")
}

export function clearIdentity(client: QueryClient) {
  localStorage.removeItem("access_token")
  void client.cancelQueries()
  client.clear()
}

export function isExpiredSession(status: number, body: unknown) {
  const detail =
    body && typeof body === "object" && "detail" in body
      ? body.detail
      : undefined
  return (
    status === 401 ||
    (status === 403 && detail === "Could not validate credentials") ||
    (status === 400 && detail === "Inactive user") ||
    (status === 404 && detail === "User not found")
  )
}
