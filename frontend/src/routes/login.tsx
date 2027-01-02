import { zodResolver } from "@hookform/resolvers/zod"
import {
  createFileRoute,

  redirect,
} from "@tanstack/react-router"
import { BookOpen, Highlighter, MessagesSquare } from "lucide-react"
import { useForm } from "react-hook-form"
import { z } from "zod"

import type { Body_login_login_access_token as AccessToken } from "@/client"
import { AuthLayout } from "@/components/Common/AuthLayout"
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import { PasswordInput } from "@/components/ui/password-input"
import useAuth, { isLoggedIn } from "@/hooks/useAuth"

const formSchema = z.object({
  username: z.email(),
  password: z
    .string()
    .min(1, { message: "请输入密码" })
    .min(8, { message: "密码至少需要 8 位" }),
}) satisfies z.ZodType<AccessToken>

type FormData = z.infer<typeof formSchema>

export const Route = createFileRoute("/login")({
  component: Login,
  beforeLoad: async () => {
    if (isLoggedIn()) {
      throw redirect({
        to: "/",
      })
    }
  },
  head: () => ({
    meta: [
      {
        title: "ADPP · 智能文档工作台",
      },
    ],
  }),
})

const features = [
  { icon: BookOpen, title: "多格式阅读", detail: "打开 PDF、Word 和 Markdown，连续翻阅、搜索原文。" },
  { icon: Highlighter, title: "划线笔记", detail: "跨段选取重点，写下想法，从笔记一键回到原文。" },
  { icon: MessagesSquare, title: "AI 跨文档问答", detail: "让 AI 综合多份资料回答问题，点击引用核对出处。" },
]

function Introduction() {
  return (
    <section className="flex items-center justify-center bg-teal-50/70 px-6 py-7 lg:p-12 dark:bg-teal-950/40">
      <div className="max-w-md">
        <div className="text-lg font-bold tracking-widest text-teal-700 dark:text-teal-300">ADPP</div>
        <h2 className="mt-2 text-2xl font-bold tracking-tight lg:text-4xl">智能文档工作台</h2>
        <p className="mt-2 text-sm text-muted-foreground lg:hidden">多格式阅读 · 跨段划线笔记 · AI 问答与引用溯源</p>
        <ul className="mt-10 hidden space-y-7 lg:block">
          {features.map(({ icon: Icon, title, detail }) => (
            <li key={title} className="flex gap-4">
              <Icon aria-hidden="true" className="mt-1 size-6 shrink-0 text-teal-700 dark:text-teal-300" />
              <div>
                <h3 className="font-semibold">{title}</h3>
                <p className="mt-1 text-sm leading-6 text-muted-foreground">{detail}</p>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}

function Login() {
  const { loginMutation } = useAuth()
  const form = useForm<FormData>({
    resolver: zodResolver(formSchema),
    mode: "onBlur",
    criteriaMode: "all",
    defaultValues: {
      username: import.meta.env.VITE_PUBLIC_DEMO_EMAIL ?? "",
      password: import.meta.env.VITE_PUBLIC_DEMO_PASSWORD ?? "",
    },
  })

  const onSubmit = (data: FormData) => {
    if (loginMutation.isPending) return
    loginMutation.mutate(data)
  }

  return (
    <AuthLayout introduction={<Introduction />}>
      <Form {...form}>
        <form
          onSubmit={form.handleSubmit(onSubmit)}
          className="flex flex-col gap-6"
        >
          <div className="flex flex-col items-center gap-2 text-center">
            <h1 className="text-2xl font-bold">登录工作台</h1>
            {import.meta.env.VITE_PUBLIC_DEMO_EMAIL && (
              <p className="text-sm leading-6 text-muted-foreground">演示账号已填好，点击下方按钮即可体验。<br />账号由访客共享，请勿上传私人资料。</p>
            )}
          </div>

          <div className="grid gap-4">
            <FormField
              control={form.control}
              name="username"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>邮箱</FormLabel>
                  <FormControl>
                    <Input
                      data-testid="email-input"
                      placeholder="user@example.com"
                      type="email"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage className="text-xs" />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="password"
              render={({ field }) => (
                <FormItem>
                  <div className="flex items-center">
                    <FormLabel>密码</FormLabel>
                  </div>
                  <FormControl>
                    <PasswordInput
                      data-testid="password-input"
                      placeholder="请输入密码"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage className="text-xs" />
                </FormItem>
              )}
            />

            <LoadingButton type="submit" loading={loginMutation.isPending}>
              {form.watch("username") === import.meta.env.VITE_PUBLIC_DEMO_EMAIL ? "进入演示工作台" : "登录"}
            </LoadingButton>
          </div>

        </form>
      </Form>
    </AuthLayout>
  )
}
