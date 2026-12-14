import { createFileRoute } from "@tanstack/react-router"

import { Workspace } from "@/components/workspace/Workspace"

export const Route = createFileRoute("/_layout/")({
  validateSearch: (search: Record<string, unknown>): { view?: "runs" } =>
    search.view === "runs" ? { view: "runs" } : {},
  component: WorkspaceRoute,
  head: () => ({ meta: [{ title: "ADPP Workspace · 文档工作台" }] }),
})

function WorkspaceRoute() {
  const { view } = Route.useSearch()
  const navigate = Route.useNavigate()
  return (
    <Workspace
      historyOpen={view === "runs"}
      onWorkspace={() => void navigate({ search: {} })}
    />
  )
}
