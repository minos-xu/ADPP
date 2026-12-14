import {
  BookOpen,
  ChevronDown,
  CircleHelp,
  Database,
  House,
  Layers3,
  LogOut,
  Settings,
  UserRound,
} from "lucide-react"
import { Link } from "@tanstack/react-router"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import type { UserPublic } from "@/client"

export function WorkspaceHeader({
  user,
  onSwitch,
  onLibrary,
  historyOpen,
}: {
  user: UserPublic
  onSwitch: () => void
  onLibrary: () => void
  historyOpen: boolean
}) {
  const display = user.full_name || user.email
  return (
    <header className="ws-header">
      <Link to="/" className="ws-brand">
        <span className="ws-logo">
          <BookOpen size={24} />
        </span>
        <span>
          <strong>ADPP Workspace</strong>
          <small>AI Document Processing Platform</small>
        </span>
      </Link>
      <nav className="ws-top-nav" aria-label="工作台导航">
        <Link
          to="/"
          search={{}}
          className={historyOpen ? undefined : "is-current"}
        >
          <House size={17} /> 文档工作台
        </Link>
        <Link
          to="/"
          search={{ view: "runs" }}
          className={historyOpen ? "is-current" : undefined}
        >
          <Layers3 size={17} /> Agent 记录
        </Link>
        <button type="button" onClick={onLibrary}>
          <Database size={17} /> 知识库管理
        </button>
      </nav>
      <div className="ws-account">
        <button
          type="button"
          className="ws-icon"
          disabled
          title="帮助尚未启用"
          aria-label="帮助尚未启用"
        >
          <CircleHelp size={19} />
        </button>
        <Link
          to="/settings"
          aria-label="账户设置"
          title="账户设置"
          className="ws-icon"
        >
          <Settings size={19} />
        </Link>
        <span className="ws-account-divider" />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label="账号菜单"
              className="ws-account-trigger"
            >
              <span className="ws-avatar">
                {display.slice(0, 1).toUpperCase()}
              </span>
              <span className="ws-account-name">{display}</span>
              <ChevronDown size={14} />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="min-w-44">
            <DropdownMenuItem asChild>
              <Link to="/settings">
                <Settings />
                账户设置
              </Link>
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={onSwitch}>
              <UserRound />
              切换账号
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={onSwitch}>
              <LogOut />
              退出登录
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </header>
  )
}
