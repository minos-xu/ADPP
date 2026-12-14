import { mkdirSync } from "node:fs"
import path from "node:path"
import { expect, type Page, test } from "@playwright/test"

const reader = {
  email: "reader@phase2.example.com",
  password: "phase2-demo-reader-only",
}
const observer = {
  email: "observer@phase2.example.com",
  password: "phase2-demo-observer-only",
}
const pdf = "多源证据分析.pdf"
const word = "研究方法记录.docx"
const markdown = "实验记录.md"

async function login(page: Page, user = reader) {
  await page.goto("/login")
  await page.getByTestId("email-input").fill(user.email)
  await page.getByTestId("password-input").fill(user.password)
  await page.locator('form button[type="submit"]').click()
  await expect(page.getByText("ADPP Workspace", { exact: true })).toBeVisible()
}

async function shot(page: Page, filename: string) {
  const dir = process.env.PHASE2_SCREENSHOT_DIR
  if (!dir) return
  mkdirSync(dir, { recursive: true })
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({
    path: path.join(dir, filename),
    animations: "disabled",
  })
}

async function expectPdf(page: Page, pageNumber: number) {
  await expect(page.getByLabel("当前页码")).toHaveValue(String(pageNumber))
  const sheet = page.locator(`[data-pdf-sheet="${pageNumber}"]`)
  const canvas = sheet.locator("canvas")
  await expect(canvas).toBeVisible()
  await expect(sheet.locator(`[data-pdf-page="${pageNumber}"]`)).toBeVisible()
  expect(
    await canvas.evaluate((node) => (node as HTMLCanvasElement).width),
  ).toBeGreaterThan(300)
}

test("workspace readers, tabs, persisted location, scope, account switch and screenshots", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1920, height: 1080 })
  await login(page)
  await expect(page.getByRole("tab", { name: pdf })).toHaveCount(1)
  await expect(page.locator(".ws-paging")).toContainText("/ 3")
  await expect(page.getByLabel("当前页码")).toBeEnabled()
  await expect(page.getByRole("button", { name: "提交检索" })).toBeDisabled()
  await expect(page.getByText("公共知识库", { exact: true })).toBeVisible()
  await expectPdf(page, Number(await page.getByLabel("当前页码").inputValue()))
  if ((await page.getByLabel("当前页码").inputValue()) !== "1") {
    await page.getByLabel("当前页码").fill("1")
    await page.getByLabel("当前页码").press("Enter")
    await expectPdf(page, 1)
  }
  await expect(page.locator('[data-pdf-page="1"]')).toContainText(
    "Framework for Reading",
  )
  await shot(page, "01_workspace_overview.png")

  await page.setViewportSize({ width: 1600, height: 900 })
  const scroll = await page
    .getByRole("region", { name: "原文", exact: true })
    .boundingBox()
  const firstSheet = await page.locator('[data-pdf-sheet="1"]').boundingBox()
  if (!scroll || !firstSheet) throw new Error("PDF 页尚未打开")
  await page.mouse.move(
    scroll.x + scroll.width / 2,
    scroll.y + scroll.height / 2,
  )
  await page.mouse.wheel(0, firstSheet.height)
  await expectPdf(page, 2)
  await page.getByRole("button", { name: "上一页" }).click()
  await expectPdf(page, 1)
  await page.getByRole("button", { name: "下一页" }).click()
  await expectPdf(page, 2)
  await page.getByRole("button", { name: "文档内搜索", exact: true }).click()
  await page
    .getByLabel("文档内搜索词")
    .fill("Reviewers locate the same evidence")
  await expect(page.getByText("1 页命中")).toBeVisible()
  await page.getByRole("button", { name: "划线笔记" }).click()
  await page
    .locator('[data-pdf-page="2"]')
    .getByText("Evaluation protocol", { exact: true })
    .first()
    .evaluate((element) => {
      const range = document.createRange()
      range.selectNodeContents(element)
      const selection = window.getSelection()
      selection?.removeAllRanges()
      selection?.addRange(range)
      element.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }))
    })
  await expect(
    page.getByRole("button", { name: "保存", exact: true }),
  ).toBeDisabled()
  await shot(page, "02_pdf_reader.png")
  await page.getByRole("button", { name: "关闭笔记" }).click()

  const position = await page.evaluate(async (filename) => {
    for (let count = 0; count < 10; count++) {
      const response = await fetch("/api/v1/workspace/documents", {
        headers: {
          Authorization: "Bearer " + localStorage.getItem("access_token"),
        },
      })
      const data = await response.json()
      const reading = data.pinned.find(
        (row: { document: { filename: string } }) =>
          row.document.filename === filename,
      )?.state.last_position
      if (reading?.page === 2) return reading.page
      await new Promise((resolve) => window.setTimeout(resolve, 150))
    }
    return null
  }, pdf)
  expect(position).toBe(2)
  await page.reload()
  await expectPdf(page, 2)

  await page.getByRole("tab", { name: word }).click()
  await expect(
    page.getByRole("heading", { name: "研究方法记录" }),
  ).toBeVisible()
  await expect(page.getByRole("cell", { name: "目标" })).toBeVisible()
  await expect(page.getByLabel("当前页码")).toHaveCount(0)
  await shot(page, "03_docx_reader.png")

  await page.getByRole("tab", { name: markdown }).click()
  await expect(
    page.getByRole("heading", { name: "实验记录", exact: true }),
  ).toBeVisible()
  await expect(page.getByRole("cell", { name: "合成研究文档" })).toBeVisible()
  await shot(page, "04_markdown_reader.png")

  await page.getByRole("button", { name: "上传文档", exact: true }).click()
  const upload = page.getByRole("dialog", { name: "上传文档" })
  await expect(upload.getByText("选择本地文件", { exact: true })).toBeVisible()
  await expect(upload.getByText("目标知识库")).toHaveCount(0)
  await shot(page, "05_upload_dialog.png")
  await upload.getByRole("button", { name: "取消" }).click()

  await page.getByLabel("检索范围", { exact: true }).selectOption("selected")
  await page.getByRole("button", { name: "选择文档 · 已选 0 / 20" }).click()
  await page
    .getByRole("checkbox", { name: new RegExp(word.replace(".", "\\.")) })
    .check()
  await expect(page.getByText("可访问的文档")).toBeVisible()
  await shot(page, "06_document_scope_selector.png")
  await page.keyboard.press("Escape")

  await page.setViewportSize({ width: 1366, height: 768 })
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(1366)
  const panels = await page
    .locator(".ws-grid")
    .evaluate((grid) =>
      Array.from(grid.children).map((panel) =>
        Math.round(panel.getBoundingClientRect().width),
      ),
    )
  expect(panels.length).toBe(3)
  expect(panels[1]).toBeGreaterThan(panels[0] + 200)
  await page.getByRole("button", { name: "折叠文档库" }).click()
  await page.getByRole("button", { name: "折叠 AI 助手" }).click()
  await expect(page.getByRole("button", { name: "展开文档库" })).toBeVisible()
  await shot(page, "07_collapsed_sidebar.png")
  await page.getByRole("button", { name: "展开文档库" }).click()
  await page.getByRole("button", { name: "展开 AI 助手" }).click()

  await page.getByRole("button", { name: "账号菜单" }).click()
  await expect(page.getByRole("menuitem", { name: "切换账号" })).toBeVisible()
  await shot(page, "08_account_switch.png")
  await page.getByRole("menuitem", { name: "切换账号" }).click()
  await expect(page.getByTestId("email-input")).toBeVisible()
  await login(page, observer)
  await expect(
    page.getByRole("button", { name: "实验室知识库指南.md", exact: true }),
  ).toBeVisible()
  await expect(
    page.getByRole("button", { name: pdf, exact: true }),
  ).toHaveCount(0)
  await expect(page.getByRole("tab", { name: pdf, exact: true })).toHaveCount(0)
  await expect(page.getByLabel("检索范围", { exact: true })).toHaveValue("all")
})

test("real upload, task status, untrusted Markdown, pin and deletion", async ({
  page,
}) => {
  const external: string[] = []
  await page.route("https://example.invalid/**", (route) => {
    external.push(route.request().url())
    return route.abort()
  })
  await login(page)
  const filename = "浏览器验收-" + Date.now() + ".md"
  await page.getByRole("button", { name: "上传文档", exact: true }).click()
  const dialog = page.getByRole("dialog", { name: "上传文档" })
  await dialog.getByLabel("选择本地文件").setInputFiles({
    name: filename,
    mimeType: "text/markdown",
    buffer: Buffer.from(
      "# 浏览器安全检查\n\n实际上传成功。\n\n![blocked](https://example.invalid/pixel)\n\n<script>document.body.dataset.bad = 'yes'</script>\n",
    ),
  })
  const upload = page.waitForResponse((response) =>
    response.url().endsWith("/documents/upload"),
  )
  await dialog.getByRole("button", { name: "上传文档" }).click()
  const response = await upload
  expect(response.status()).toBe(202)
  const { document_id, task_id } = await response.json()
  await expect(
    page.getByRole("heading", { name: "浏览器安全检查" }),
  ).toBeVisible()
  await expect(page.getByText("实际上传成功。", { exact: true })).toBeVisible()
  expect(external).toHaveLength(0)
  expect(await page.locator("body").getAttribute("data-bad")).toBeNull()
  await expect
    .poll(() =>
      page.evaluate(async (id) => {
        const response = await fetch("/api/v1/tasks/" + id, {
          headers: {
            Authorization: "Bearer " + localStorage.getItem("access_token"),
          },
        })
        return (await response.json()).status
      }, task_id),
    )
    .toBe("succeeded")

  const rowAction = () =>
    page.getByRole("button", { name: filename + " 的操作" }).first()
  await rowAction().click()
  await page.getByRole("menuitem", { name: "固定文档", exact: true }).click()
  await expect(
    page
      .locator(".ws-library-group")
      .first()
      .getByRole("button", { name: filename, exact: true }),
  ).toBeVisible()
  await page.reload()
  await expect(page.getByRole("tab", { name: filename })).toHaveCount(1)
  await rowAction().click()
  await page.getByRole("menuitem", { name: "取消固定", exact: true }).click()

  const codes = await page.evaluate(async (id) => {
    const publicDocs = await fetch("/api/v1/documents?scope=public", {
      headers: {
        Authorization: "Bearer " + localStorage.getItem("access_token"),
      },
    }).then((response) => response.json())
    const auth = {
      Authorization: "Bearer " + localStorage.getItem("access_token"),
    }
    return Promise.all([
      fetch("/api/v1/documents/" + id + "/content").then(
        (response) => response.status,
      ),
      fetch("/api/v1/documents/" + publicDocs.data[0].id, {
        method: "DELETE",
        headers: auth,
      }).then((response) => response.status),
      fetch("/api/v1/documents/00000000-0000-0000-0000-000000000000/content", {
        headers: auth,
      }).then((response) => response.status),
      fetch("/api/v1/documents/" + id + "/reading-position", {
        method: "PATCH",
        headers: { ...auth, "Content-Type": "application/json" },
        body: JSON.stringify({
          revision: "d".repeat(64),
          segment_id: "line-1",
        }),
      }).then((response) => response.status),
    ])
  }, document_id)
  expect(codes).toEqual([401, 403, 404, 409])

  await rowAction().click()
  await page.getByRole("menuitem", { name: "删除文档", exact: true }).click()
  await page
    .getByRole("dialog", { name: "删除文档" })
    .getByRole("button", { name: "确认删除" })
    .click()
  await expect(page.getByRole("tab", { name: filename })).toHaveCount(0)
  await expect(
    page.getByRole("button", { name: filename, exact: true }),
  ).toHaveCount(0)
})

test("registration and post-registration login retain the existing auth flow", async ({
  page,
}) => {
  const user = {
    email: "reader-ui-" + Date.now() + "@phase2.example.com",
    password: "phase2-browser-test-account",
  }
  await page.goto("/signup")
  await page.getByTestId("full-name-input").fill("新注册研读者")
  await page.getByTestId("email-input").fill(user.email)
  await page.getByTestId("password-input").fill(user.password)
  await page.getByTestId("confirm-password-input").fill(user.password)
  await page.locator('form button[type="submit"]').click()
  await expect(page).toHaveURL(/\/login$/)
  await login(page, user)
  await expect(page.getByText("新注册研读者")).toBeVisible()
  await expect(
    page.getByRole("button", { name: "实验室知识库指南.md", exact: true }),
  ).toBeVisible()
  await expect(
    page.getByRole("button", { name: pdf, exact: true }),
  ).toHaveCount(0)
})
