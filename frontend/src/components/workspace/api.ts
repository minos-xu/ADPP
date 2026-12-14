import {
  type AgentInput,
  type Anchor,
  type AnchorDraft,
  ApiError,
  type DocumentPublic,
  type DocumentsPublic,
  type NoteCreate,
  type NotePublic,
  type NotesPublic,
  type NoteUpdate,
  OpenAPI,
  type ReadingContent,
  type ReadingPosition,
  type ReadingState,
  type RunDetail,
  type RunPage,
  type TaskSubmitted,
  type WorkspaceDocuments,
} from "@/client"
import type { ApiRequestOptions } from "@/client/core/ApiRequestOptions"
import { request } from "@/client/core/request"
import { accessToken, isExpiredSession } from "@/lib/session"

const base = "/api/v1"
const path = (id: string) => base + "/documents/" + encodeURIComponent(id)
export type Visibility = "private" | "public"

function call<T>(options: ApiRequestOptions<T>, signal?: AbortSignal) {
  const pending = request<T>(OpenAPI, options)
  const cancel = () => pending.cancel()
  if (signal?.aborted) cancel()
  signal?.addEventListener("abort", cancel, { once: true })
  return pending.finally(() => signal?.removeEventListener("abort", cancel))
}

export const documents = {
  list: (q: string, offset: number, signal?: AbortSignal) =>
    call<DocumentsPublic>(
      {
        method: "GET",
        url: base + "/documents",
        query: { scope: "all", q: q.trim() || undefined, offset, limit: 30 },
      },
      signal,
    ),
  detail: (id: string, signal?: AbortSignal) =>
    call<DocumentPublic>({ method: "GET", url: path(id) }, signal),
  upload: (file: File, visibility: Visibility) =>
    call<TaskSubmitted>({
      method: "POST",
      url: base + "/documents/upload",
      formData: { file, visibility },
    }),
  retry: (id: string) =>
    call<TaskSubmitted>({ method: "POST", url: path(id) + "/retry" }),
  remove: (id: string) => call<void>({ method: "DELETE", url: path(id) }),
  content: (
    id: string,
    offset: number,
    revision?: string | null,
    signal?: AbortSignal,
  ) =>
    call<ReadingContent>(
      {
        method: "GET",
        url: path(id) + "/content",
        query: { offset, revision: revision || undefined },
      },
      signal,
    ),
  segment: (
    id: string,
    revision: string,
    segmentId: string,
    signal?: AbortSignal,
  ) =>
    call<ReadingContent>(
      {
        method: "GET",
        url: path(id) + "/content",
        query: { revision, segment_id: segmentId },
      },
      signal,
    ),
  open: (id: string) =>
    call<ReadingState>({ method: "POST", url: path(id) + "/open" }),
  pin: (id: string, pinned: boolean) =>
    call<ReadingState>({
      method: pinned ? "PUT" : "DELETE",
      url: path(id) + "/pin",
    }),
  position: (id: string, position: ReadingPosition) =>
    call<ReadingState>({
      method: "PATCH",
      url: path(id) + "/reading-position",
      body: position,
      mediaType: "application/json",
    }),
  workspace: async (signal?: AbortSignal) => {
    const fetchPage = (pinned_offset: number) =>
      call<WorkspaceDocuments>(
        {
          method: "GET",
          url: base + "/workspace/documents",
          query: { limit: 100, pinned_offset },
        },
        signal,
      )
    const response = await fetchPage(0)
    let size = response.pinned.length
    while (size === 100) {
      const page = await fetchPage(response.pinned.length)
      size = page.pinned.length
      response.pinned.push(...page.pinned)
    }
    return response
  },
}

const agentPath = base + "/agent"
export const agent = {
  run: (mode: "search" | "locate", body: AgentInput, signal: AbortSignal) =>
    call<RunDetail>(
      {
        method: "POST",
        url: agentPath + "/" + mode,
        mediaType: "application/json",
        body,
      },
      signal,
    ),
  list: (offset: number, signal: AbortSignal) =>
    call<RunPage>(
      { method: "GET", url: agentPath + "/runs", query: { offset } },
      signal,
    ),
  detail: (id: string, signal: AbortSignal) =>
    call<RunDetail>(
      { method: "GET", url: agentPath + "/runs/" + encodeURIComponent(id) },
      signal,
    ),
  remove: (id: string) =>
    call<void>({
      method: "DELETE",
      url: agentPath + "/runs/" + encodeURIComponent(id),
    }),
}

export const notes = {
  list: (id: string, offset: number, signal?: AbortSignal, limit = 20) =>
    call<NotesPublic>(
      { method: "GET", url: path(id) + "/notes", query: { offset, limit } },
      signal,
    ),
  create: (id: string, body: NoteCreate) =>
    call<NotePublic>({
      method: "POST",
      url: path(id) + "/notes",
      body,
      mediaType: "application/json",
    }),
  update: (id: string, noteId: string, body: NoteUpdate) =>
    call<NotePublic>({
      method: "PATCH",
      url: path(id) + "/notes/" + encodeURIComponent(noteId),
      body,
      mediaType: "application/json",
    }),
  remove: (id: string, noteId: string) =>
    call<void>({
      method: "DELETE",
      url: path(id) + "/notes/" + encodeURIComponent(noteId),
    }),
  resolve: (id: string, body: AnchorDraft, signal?: AbortSignal) =>
    call<Anchor>(
      {
        method: "POST",
        url: path(id) + "/locations/resolve",
        body,
        mediaType: "application/json",
      },
      signal,
    ),
}

export const notesKey = (id: string) => ["notes", id] as const

function errorCode(error: ApiError) {
  const body = error.body
  const detail =
    body && typeof body === "object" && "detail" in body ? body.detail : null
  return detail && typeof detail === "object" && "code" in detail
    ? detail.code
    : null
}

export function agentError(error: unknown) {
  if (!(error instanceof ApiError)) return errorText(error)
  if (error.status === 404) return "所选文档缺失或已失去读取权限，请重新选择。"
  if (error.status !== 429) return errorText(error)
  switch (errorCode(error)) {
    case "agent_busy":
      return "已有检索正在执行，请稍后再试。"
    case "rate_limit":
      return "已达到检索频率上限，请稍后再试。"
    case "model_budget_exhausted":
      return "当前模型额度不足，暂时无法执行此检索。"
    case "agent_model_limit":
      return "本次检索已达到模型调用上限，请缩小检索范围后再试。"
    default:
      return "检索暂时受限，请稍后再试。"
  }
}

export function noteError(error: unknown) {
  if (error instanceof ApiError) {
    switch (errorCode(error)) {
      case "note_conflict":
        return "笔记已有更新。重新载入后再编辑。"
      case "anchor_stale":
        return "原文版本已变化。请重新定位或重新选择文字。"
      case "snapshot_unavailable":
        return "当前没有可用的阅读快照。"
      case "invalid_anchor":
        return "选区无法与原文核对。请重新选择文字。"
      case "not_found":
        return "笔记不存在，或当前账号无法访问。"
    }
  }
  return errorText(error)
}

export function errorText(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 404) return "文档不存在，或你已失去访问权限。"
    if (error.status === 403) return "当前账号没有执行此操作的权限。"
    if (error.status === 409) return "文档状态已变化，请刷新后重试。"
    if (error.status === 413) return "文件超过服务端允许的大小。"
    if (error.status === 415)
      return "文件格式不受支持，或文件内容与扩展名不符。"
    const body = error.body
    if (
      body &&
      typeof body === "object" &&
      "detail" in body &&
      typeof body.detail === "string"
    )
      return body.detail
  }
  return error instanceof Error ? error.message : "请求失败，请稍后重试。"
}

export async function fileBytes(id: string, signal?: AbortSignal) {
  const url = OpenAPI.BASE + path(id) + "/download"
  const token = accessToken()
  const response = await fetch(url, {
    headers: token ? { Authorization: "Bearer " + token } : {},
    signal,
    cache: "no-store",
    redirect: "error",
  })
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    if (isExpiredSession(response.status, body) && token === accessToken()) {
      localStorage.removeItem("access_token")
      window.location.replace("/login")
    }
    throw new ApiError(
      { method: "GET", url },
      {
        url,
        ok: false,
        status: response.status,
        statusText: response.statusText,
        body,
      },
      "无法读取原文件。",
    )
  }
  const maxBytes = 50 * 1024 * 1024
  if (Number(response.headers.get("Content-Length")) > maxBytes) {
    await response.body?.cancel()
    throw new Error("文件超过 50 MiB 的预览上限。")
  }
  const blob = await response.blob()
  if (blob.size > maxBytes) throw new Error("文件超过 50 MiB 的预览上限。")
  return blob
}

export async function saveFile(document: DocumentPublic) {
  const blob = await fileBytes(document.id)
  const url = URL.createObjectURL(blob)
  const anchor = window.document.createElement("a")
  anchor.href = url
  anchor.download = document.filename
  anchor.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
