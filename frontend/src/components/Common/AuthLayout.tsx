import { Appearance } from "@/components/Common/Appearance"
import { Logo } from "@/components/Common/Logo"
import { Footer } from "./Footer"

interface AuthLayoutProps {
  children: React.ReactNode
  introduction?: React.ReactNode
}

export function AuthLayout({ children, introduction }: AuthLayoutProps) {
  return (
    <div className="grid min-h-svh lg:grid-cols-2">
      {introduction ?? (
      <div className="bg-muted dark:bg-zinc-900 relative hidden lg:flex lg:items-center lg:justify-center">
        <Logo variant="full" className="h-16" asLink={false} />
      </div>
      )}
      <div className="flex flex-col gap-4 p-6 md:p-10">
        <div className="flex justify-end">
          <Appearance />
        </div>
        <div className="flex flex-1 items-center justify-center">
          <div className="w-full max-w-xs">{children}</div>
        </div>
        {introduction ? (
          <footer className="flex justify-between border-t pt-4 text-sm text-muted-foreground">
            <span>ADPP Workspace</span>
            <a className="hover:underline" href="https://github.com/minos-xu/ADPP" target="_blank" rel="noreferrer">查看 GitHub 源码 ↗</a>
          </footer>
        ) : <Footer />}
      </div>
    </div>
  )
}
