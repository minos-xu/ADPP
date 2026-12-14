import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import {
  BookOpen,
  LoaderCircle,
  PanelLeftOpen,
  PanelRightOpen,
  Upload,
} from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { toast } from "sonner"
import {
  ApiError,
  type DocumentLocation,
  type DocumentPublic,
  type ReadingPosition,
  type WorkspaceDocuments,
} from "@/client"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import useAuth from "@/hooks/useAuth"
import { accessToken } from "@/lib/session"
import { AgentHistory } from "./AgentHistory"
import { AssistantPanel } from "./AssistantPanel"
import { documents, errorText, notesKey, saveFile } from "./api"
import { DocumentRow, DocumentSidebar } from "./DocumentSidebar"
import { DocumentTabs } from "./DocumentTabs"
import { DocumentViewer } from "./DocumentViewer"
import { UploadDocumentDialog } from "./UploadDocumentDialog"
import { WorkspaceHeader } from "./WorkspaceHeader"
import "./workspace.css"

const libraryKey = ["workspace", "library"]
const stateKey = ["workspace", "state"]
const inProgress = (doc: DocumentPublic) =>
  ["pending", "running"].includes(doc.status)

function useLibrary(q: string, enabled = true) {
  return useInfiniteQuery({
    queryKey: [...libraryKey, q],
    enabled,
    queryFn: ({ signal, pageParam }) => documents.list(q, pageParam, signal),
    initialPageParam: 0,
    getNextPageParam: (last, _pages, offset) =>
      offset + last.data.length < last.count && last.data.length
        ? offset + last.data.length
        : undefined,
    refetchInterval: (query) =>
      query.state.data?.pages.some((page) => page.data.some(inProgress))
        ? 1600
        : false,
  })
}

export function Workspace({
  historyOpen,
  onWorkspace,
}: {
  historyOpen: boolean
  onWorkspace: () => void
}) {
  const { user, logout, userError, reloadUser } = useAuth()
  const queryClient = useQueryClient()
  const [activeId, setActiveId] = useState<string | null>()
  const [localTabs, setLocalTabs] = useState<DocumentPublic[]>([])
  const [closed, setClosed] = useState<string[]>([])
  const [search, setSearch] = useState("")
  const [queryText, setQueryText] = useState("")
  const [leftCollapsed, setLeftCollapsed] = useState(false)
  const [rightCollapsed, setRightCollapsed] = useState(false)
  const [uploadOpen, setUploadOpen] = useState(false)
  const [manage, setManage] = useState(false)
  const [confirm, setConfirm] = useState<DocumentPublic>()
  const [citation, setCitation] = useState<{
    location: DocumentLocation
    key: number
  }>()
  const readingRequest = useRef<AbortController>(null)
  const jumpCount = useRef(0)
  useEffect(() => () => readingRequest.current?.abort(), [])

  useEffect(() => {
    const timer = window.setTimeout(() => setQueryText(search.trim()), 230)
    return () => window.clearTimeout(timer)
  }, [search])

  const catalog = useLibrary("")
  const filtered = useLibrary(queryText, !!queryText)
  const library = queryText ? filtered : catalog
  const items = library.data?.pages.flatMap((page) => page.data) || []
  const available = catalog.data?.pages.flatMap((page) => page.data) || []
  const state = useQuery({
    queryKey: stateKey,
    queryFn: ({ signal }) => documents.workspace(signal),
  })
  const pins = state.data?.pinned
  const recents = state.data?.recent
  const pinnedIds = new Set(pins?.map((entry) => entry.document.id))
  const tabs = useMemo(() => {
    const byId = new Map<string, DocumentPublic>()
    for (const entry of [...(pins || []), ...(recents || [])])
      byId.set(entry.document.id, entry.document)
    for (const doc of localTabs) byId.set(doc.id, byId.get(doc.id) ?? doc)
    return [...byId.values()].filter(
      (doc) =>
        !closed.includes(doc.id) ||
        pins?.some((entry) => entry.document.id === doc.id),
    )
  }, [closed, localTabs, pins, recents])

  useEffect(() => {
    if (state.data && activeId === undefined) setActiveId(tabs[0]?.id || null)
  }, [activeId, state.data, tabs])

  useEffect(() => {
    if (!pins && !recents) return
    const ids = new Set(
      [...(pins || []), ...(recents || [])].map((entry) => entry.document.id),
    )
    setLocalTabs((current) =>
      current.some((doc) => ids.has(doc.id))
        ? current.filter((doc) => !ids.has(doc.id))
        : current,
    )
  }, [pins, recents])

  const active = useQuery({
    queryKey: ["workspace", "detail", activeId],
    queryFn: ({ signal }) => documents.detail(activeId || "", signal),
    enabled: !!activeId,
    refetchInterval: (query) =>
      query.state.data && inProgress(query.state.data) ? 1600 : false,
    retry: (count, error) =>
      !(error instanceof ApiError && error.status === 404) && count < 1,
  })

  const invalidate = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["workspace"] })
  }, [queryClient])
  const removeTab = useCallback(
    (id: string) => {
      setLocalTabs((current) => current.filter((item) => item.id !== id))
      setClosed((current) =>
        current.includes(id) ? current : [...current, id],
      )
      setActiveId((current) => (current === id ? null : current))
      queryClient.removeQueries({ queryKey: ["reader", id] })
      queryClient.removeQueries({ queryKey: notesKey(id) })
    },
    [queryClient],
  )
  const onMissing = useCallback(() => {
    if (activeId) {
      removeTab(activeId)
      invalidate()
    }
  }, [activeId, invalidate, removeTab])

  useEffect(() => {
    if (active.error instanceof ApiError && active.error.status === 404)
      onMissing()
  }, [active.error, onMissing])

  const open = useMutation({
    mutationFn: documents.open,
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: stateKey }),
    onError: (error, id) => {
      if (error instanceof ApiError && error.status === 404) removeTab(id)
      toast.error(errorText(error))
    },
  })
  const { mutate: recordPosition } = useMutation({
    mutationFn: ({ id, position }: { id: string; position: ReadingPosition }) =>
      documents.position(id, position),
    onSuccess: (result) => {
      queryClient.setQueryData<WorkspaceDocuments>(stateKey, (existing) => {
        if (!existing) return existing
        const merge = (entry: WorkspaceDocuments["pinned"][number]) =>
          entry.document.id === result.document_id
            ? {
                ...entry,
                state: { ...entry.state, last_position: result.last_position },
              }
            : entry
        return {
          pinned: existing.pinned.map(merge),
          recent: existing.recent.map(merge),
        }
      })
    },
    onError: (error) => {
      if (!(error instanceof ApiError && [404, 409].includes(error.status)))
        toast.error(errorText(error))
    },
  })
  const rememberPosition = useCallback(
    (id: string, position: ReadingPosition) => recordPosition({ id, position }),
    [recordPosition],
  )
  const pin = useMutation({
    mutationFn: ({ id, pinned }: { id: string; pinned: boolean }) =>
      documents.pin(id, pinned),
    onSuccess: invalidate,
    onError: (error) => toast.error(errorText(error)),
  })
  const retry = useMutation({
    mutationFn: documents.retry,
    onSuccess: () => {
      toast.info("已提交重新处理")
      invalidate()
    },
    onError: (error) => toast.error(errorText(error)),
  })
  const remove = useMutation({
    mutationFn: documents.remove,
    onSuccess: (_, id) => {
      removeTab(id)
      setConfirm(undefined)
      toast.success("文档已删除")
      invalidate()
    },
    onError: (error) => toast.error(errorText(error)),
  })

  function openTab(doc: DocumentPublic) {
    setCitation(undefined)
    setClosed((current) => current.filter((id) => id !== doc.id))
    if (!tabs.some((tab) => tab.id === doc.id))
      setLocalTabs((current) =>
        current.some((tab) => tab.id === doc.id) ? current : [...current, doc],
      )
    setActiveId(doc.id)
    setManage(false)
    open.mutate(doc.id)
  }

  async function openCitation(location: DocumentLocation) {
    readingRequest.current?.abort()
    const controller = new AbortController()
    readingRequest.current = controller
    const token = accessToken()
    try {
      const document = await documents.detail(
        location.document_id,
        controller.signal,
      )
      if (controller.signal.aborted || token !== accessToken()) return
      openTab(document)
      setCitation({ location, key: ++jumpCount.current })
      onWorkspace()
    } catch (cause) {
      if (!controller.signal.aborted && token === accessToken())
        toast.error(errorText(cause))
    }
  }

  const actions = {
    onOpen: openTab,
    onPin: (doc: DocumentPublic, pinned: boolean) =>
      pin.mutate({ id: doc.id, pinned }),
    onRetry: (doc: DocumentPublic) => retry.mutate(doc.id),
    onDelete: setConfirm,
    onDownload: (doc: DocumentPublic) => {
      void saveFile(doc).catch((error) => toast.error(errorText(error)))
    },
  }
  const shown =
    active.data?.id === activeId
      ? active.data
      : tabs.find((doc) => doc.id === activeId)
  const lastPosition = [...(pins || []), ...(recents || [])].find(
    (entry) => entry.document.id === activeId,
  )?.state.last_position

  if (!user)
    return (
      <main className="ws-bootstrap">
        {userError ? (
          <>
            <p role="alert">{errorText(userError)}</p>
            <button
              type="button"
              className="ws-subtle"
              onClick={() => void reloadUser()}
            >
              重试
            </button>
            <button type="button" onClick={logout}>
              返回登录
            </button>
          </>
        ) : (
          <>
            <LoaderCircle className="ws-spin" size={25} />
            正在载入账号…
          </>
        )}
      </main>
    )
  return (
    <main className="workspace">
      <WorkspaceHeader
        user={user}
        onSwitch={logout}
        onLibrary={() => {
          onWorkspace()
          setManage(true)
        }}
        historyOpen={historyOpen}
      />
      {historyOpen ? (
        <AgentHistory
          key={user.id}
          owner={user.id}
          onOpen={(target) => void openCitation(target)}
        />
      ) : (
        <div
          className="ws-grid"
          data-left-collapsed={leftCollapsed}
          data-right-collapsed={rightCollapsed}
        >
          {leftCollapsed ? (
            <aside className="ws-rail">
              <button
                type="button"
                className="ws-icon"
                aria-label="展开文档库"
                title="展开文档库"
                onClick={() => setLeftCollapsed(false)}
              >
                <PanelLeftOpen size={21} />
              </button>
            </aside>
          ) : (
            <DocumentSidebar
              items={items}
              pinned={(pins || []).map((entry) => entry.document)}
              active={activeId || undefined}
              total={library.data?.pages[0]?.count || 0}
              admin={!!user.is_superuser}
              search={search}
              onSearch={setSearch}
              onUpload={() => setUploadOpen(true)}
              onCollapse={() => setLeftCollapsed(true)}
              loading={library.isLoading}
              error={(library.error && errorText(library.error)) || undefined}
              retry={() => void library.refetch()}
              hasMore={library.hasNextPage}
              loadMore={() => void library.fetchNextPage()}
              actions={actions}
            />
          )}
          <section className="ws-center" aria-label="文档阅读区">
            <DocumentTabs
              docs={tabs}
              pinned={pinnedIds}
              active={activeId || undefined}
              onSelect={openTab}
              onClose={removeTab}
              onLibrary={() => setManage(true)}
            />
            {shown ? (
              <DocumentViewer
                key={shown.id}
                document={shown}
                initialPosition={lastPosition}
                citation={
                  citation?.location.document_id === shown.id
                    ? citation
                    : undefined
                }
                onPosition={rememberPosition}
                onMissing={onMissing}
                onDownload={() => actions.onDownload(shown)}
              />
            ) : (
              <div className="ws-reader-empty">
                <span>
                  <BookOpen size={31} />
                </span>
                <h2>
                  {activeId || state.isLoading
                    ? "正在加载文档…"
                    : "打开一份文档"}
                </h2>
                <p>
                  {active.error
                    ? errorText(active.error)
                    : state.error
                      ? errorText(state.error)
                      : "从文档库选择文件，或上传一份新文档开始阅读。"}
                </p>
                {!activeId && (
                  <button
                    type="button"
                    className="ws-primary"
                    onClick={() => setUploadOpen(true)}
                  >
                    <Upload size={16} /> 上传文档
                  </button>
                )}
              </div>
            )}
          </section>
          {rightCollapsed ? (
            <aside className="ws-rail">
              <button
                type="button"
                className="ws-icon"
                aria-label="展开 AI 助手"
                title="展开 AI 助手"
                onClick={() => setRightCollapsed(false)}
              >
                <PanelRightOpen size={21} />
              </button>
            </aside>
          ) : (
            <AssistantPanel
              key={user.id}
              onOpen={(target) => void openCitation(target)}
              available={available}
              hasMore={catalog.hasNextPage}
              loadMore={() => void catalog.fetchNextPage()}
              onCollapse={() => setRightCollapsed(true)}
            />
          )}
        </div>
      )}
      <UploadDocumentDialog
        admin={!!user.is_superuser}
        open={uploadOpen}
        onOpenChange={setUploadOpen}
        onUploaded={(id) => {
          setManage(false)
          setActiveId(id)
          open.mutate(id)
          toast.info("文档已提交，正在等待处理")
          invalidate()
        }}
      />
      <Dialog open={manage} onOpenChange={setManage}>
        <DialogContent className="ws-dialog">
          <DialogHeader>
            <DialogTitle>知识库管理</DialogTitle>
            <DialogDescription>
              查看和维护当前账号可访问的文档。
            </DialogDescription>
          </DialogHeader>
          <div className="ws-management">
            {(["private", "public"] as const).map((scope) => (
              <section key={scope}>
                <h3>{scope === "private" ? "私人知识库" : "公共知识库"}</h3>
                {available
                  .filter((doc) => doc.visibility === scope)
                  .map((doc) => (
                    <DocumentRow
                      key={doc.id}
                      document={doc}
                      pinned={pinnedIds.has(doc.id)}
                      admin={!!user.is_superuser}
                      actions={actions}
                    />
                  ))}
                {!available.some((doc) => doc.visibility === scope) && (
                  <p className="ws-list-empty">暂无文档</p>
                )}
              </section>
            ))}
            {catalog.hasNextPage && (
              <button
                type="button"
                className="ws-subtle"
                onClick={() => void catalog.fetchNextPage()}
              >
                加载更多
              </button>
            )}
          </div>
          <div className="ws-dialog-actions">
            <button
              type="button"
              className="ws-primary"
              onClick={() => {
                setManage(false)
                setUploadOpen(true)
              }}
            >
              <Upload size={16} /> 上传文档
            </button>
          </div>
        </DialogContent>
      </Dialog>
      <Dialog
        open={!!confirm}
        onOpenChange={(next) => {
          if (!next && !remove.isPending) setConfirm(undefined)
        }}
      >
        <DialogContent className="ws-dialog">
          <DialogHeader>
            <DialogTitle>删除文档</DialogTitle>
            <DialogDescription>
              确认删除 {confirm?.filename}？此操作无法撤销。
            </DialogDescription>
          </DialogHeader>
          <div className="ws-dialog-actions">
            <button
              type="button"
              className="ws-subtle"
              disabled={remove.isPending}
              onClick={() => setConfirm(undefined)}
            >
              取消
            </button>
            <button
              type="button"
              className="ws-danger"
              disabled={remove.isPending}
              onClick={() => {
                if (confirm) remove.mutate(confirm.id)
              }}
            >
              确认删除
            </button>
          </div>
        </DialogContent>
      </Dialog>
    </main>
  )
}
