import { expect, type Page, test } from "@playwright/test"

const pdf = "多源证据分析.pdf"
const word = "研究方法记录.docx"
const markdown = "实验记录.md"
const query = "比较评估协议与证据采集步骤"

async function login(page: Page, observer = false) {
  await page.goto("/login")
  await page
    .getByTestId("email-input")
    .fill(
      observer ? "observer@phase2.example.com" : "reader@phase2.example.com",
    )
  await page
    .getByTestId("password-input")
    .fill(observer ? "phase2-demo-observer-only" : "phase2-demo-reader-only")
  await page.locator('form button[type="submit"]').click()
  await expect(page.getByRole("heading", { name: "AI 助手" })).toBeVisible()
}

test("verified search, literal locate, original source and isolated history", async ({
  page,
}, info) => {
  const shot = async (name: string) => {
    await page.evaluate(() => document.fonts.ready)
    await page.screenshot({
      path: info.outputPath(name),
      animations: "disabled",
    })
  }
  await login(page)
  await page.getByRole("tab", { name: pdf }).click()
  const currentPage = page.getByLabel("当前页码")
  await expect(currentPage).toBeEnabled()
  await currentPage.fill("1")
  await currentPage.press("Enter")
  await expect(currentPage).toHaveValue("1")
  await expect(page.locator('.textLayer[data-pdf-page="1"]')).toBeVisible()
  await page.getByLabel("检索范围").selectOption("selected")
  await page.getByRole("button", { name: "选择文档 · 已选 0 / 20" }).click()
  await page
    .getByRole("checkbox", { name: new RegExp(pdf.replace(".", "\\.")) })
    .check()
  await page
    .getByRole("checkbox", { name: new RegExp(word.replace(".", "\\.")) })
    .check()
  await expect(
    page.getByRole("button", { name: "选择文档 · 已选 2 / 20" }),
  ).toBeVisible()
  await shot("05_custom_scope.png")
  await page.keyboard.press("Escape")
  await page.getByRole("textbox", { name: "搜索问题" }).fill(query)
  await page.getByRole("button", { name: "提交检索" }).click()
  await expect(page.getByRole("heading", { name: "综合回答" })).toBeVisible()
  await expect(
    page.getByText("PDF 通过评估协议约定复查方法", { exact: false }),
  ).toBeVisible()
  await shot("01_search_answer.png")
  await expect(
    page.getByRole("heading", { name: "引用来源（2）" }),
  ).toBeVisible()
  await expect(
    page.getByRole("button", { name: new RegExp(`打开原文 ${word}`) }),
  ).toBeVisible()
  await page
    .getByRole("heading", { name: "引用来源（2）" })
    .evaluate((heading) => heading.scrollIntoView({ block: "start" }))
  await shot("02_multiple_citations.png")

  await page.getByRole("button", { name: "定位引用 1" }).click()
  await expect(page.getByRole("tab", { name: pdf })).toHaveAttribute(
    "aria-selected",
    "true",
  )
  await expect(currentPage).toHaveValue("2")
  await expect(page.locator('.textLayer[data-pdf-page="2"]')).toBeVisible()
  await expect(page.locator(".ws-pdf-marks span").first()).toBeVisible()
  await shot("04_open_source.png")

  await page.getByRole("button", { name: "文件定位", exact: true }).click()
  await page.getByLabel("匹配方式").selectOption("literal")
  await page.getByRole("textbox", { name: "文件定位条件" }).fill("证据采集步骤")
  await page.getByRole("button", { name: "提交检索" }).click()
  await expect(
    page.getByRole("heading", { name: "匹配文件（1）" }),
  ).toBeVisible()
  await expect(
    page.getByText("已核对 2 份正文快照的区分大小写字面匹配。"),
  ).toBeVisible()
  await shot("03_file_locate.png")
  await page
    .getByRole("button", { name: new RegExp(`打开原文 ${word}`) })
    .click()
  await expect(page.getByRole("tab", { name: word })).toHaveAttribute(
    "aria-selected",
    "true",
  )
  await expect(
    page.getByRole("heading", { name: "证据采集步骤" }),
  ).toBeVisible()
  await expect(
    page
      .locator(".ws-anchor-mark")
      .filter({ hasText: /^证据采集步骤$/ })
      .first(),
  ).toBeVisible()
  await page.getByRole("button", { name: "选择文档 · 已选 2 / 20" }).click()
  await page.getByRole("button", { name: "清空选择" }).click()
  await page.getByRole("checkbox", { name: new RegExp(markdown) }).check()
  await page.keyboard.press("Escape")
  await page
    .getByRole("textbox", { name: "文件定位条件" })
    .fill("保留最近访问位置")
  await page.getByRole("button", { name: "提交检索" }).click()
  await page
    .getByRole("button", { name: new RegExp(`打开原文 ${markdown}`) })
    .click()
  await expect(
    page
      .locator(".ws-markdown-source .ws-anchor-mark")
      .filter({ hasText: /^保留最近访问位置$/ })
      .first(),
  ).toBeVisible()

  await page.getByRole("button", { name: "智能搜索", exact: true }).click()
  await page
    .getByRole("textbox", { name: "搜索问题" })
    .fill("火星仓库有多少存货？")
  await page.getByRole("button", { name: "提交检索" }).click()
  await expect(
    page.getByText("当前检索范围内证据不足，无法给出可信结果。"),
  ).toBeVisible()
  await shot("06_insufficient_evidence.png")

  await page.getByRole("link", { name: "Agent 记录" }).click()
  await expect(page.getByRole("heading", { name: "Agent 记录" })).toBeVisible()
  await page.getByRole("button", { name: new RegExp(query) }).click()
  await expect(page.getByRole("heading", { name: "执行事件" })).toBeVisible()
  await expect(
    page.getByRole("heading", { name: "引用来源（2）" }),
  ).toBeVisible()
  await shot("07_run_history.png")
  await page.getByRole("button", { name: "删除记录" }).click()
  await page.getByRole("button", { name: "确认删除" }).click()
  await expect(
    page.getByRole("button", { name: new RegExp(query) }),
  ).toHaveCount(0)

  await page.getByRole("button", { name: "账号菜单" }).click()
  await page.getByRole("menuitem", { name: "切换账号" }).click()
  await login(page, true)
  await page.getByRole("link", { name: "Agent 记录" }).click()
  await expect(page.getByText("暂无检索记录。")).toBeVisible()
  await expect(page.getByText("火星仓库有多少存货？")).toHaveCount(0)
})

test("provider failure is shown and a request from a prior identity is ignored", async ({
  page,
}) => {
  await login(page)
  const input = page.getByRole("textbox", { name: "搜索问题" })
  const submit = page.getByRole("button", { name: "提交检索" })
  await input.fill("模拟失败")
  await submit.click()
  await expect(
    page.getByRole("alert").getByText("这次请求未能生成可用结果"),
  ).toBeVisible()
  let release: () => void = () => {}
  let entered: () => void = () => {}
  const started = new Promise<void>((done) => {
    entered = done
  })
  const pending = new Promise<void>((done) => {
    release = done
  })
  await page.route("**/api/v1/agent/search", async (route) => {
    entered()
    await pending
    await route
      .fulfill({
        json: {
          status: "ok",
          result: { status: "ok", answer: "prior-identity-response" },
        },
      })
      .catch(() => {})
  })
  await input.fill("延迟响应")
  await submit.click()
  await started
  await expect(page.getByText("正在检索文档…")).toBeVisible()
  await page.getByRole("button", { name: "账号菜单" }).click()
  await page.getByRole("menuitem", { name: "切换账号" }).click()
  await login(page, true)
  release()
  await expect(page.getByText("prior-identity-response")).toHaveCount(0)
  await expect(page.getByRole("textbox", { name: "搜索问题" })).toHaveValue("")
})
