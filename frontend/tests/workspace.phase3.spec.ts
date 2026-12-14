import { expect, type Locator, type Page, test } from "@playwright/test"

const pdf = "多源证据分析.pdf"
const word = "研究方法记录.docx"
const markdown = "实验记录.md"
const sharedMarkdown = "实验室知识库指南.md"
const reader = {
  email: "reader@phase2.example.com",
  password: "phase2-demo-reader-only",
}
const observer = {
  email: "observer@phase2.example.com",
  password: "phase2-demo-observer-only",
}

async function login(page: Page, account = reader) {
  await page.goto("/login")
  await page.getByTestId("email-input").fill(account.email)
  await page.getByTestId("password-input").fill(account.password)
  await page.locator('form button[type="submit"]').click()
  await expect(page.getByText("ADPP Workspace", { exact: true })).toBeVisible()
}

async function selectText(target: Locator, enableSelection = true) {
  const mode = target.page().getByRole("button", { name: "划线笔记" })
  if (enableSelection && (await mode.getAttribute("aria-pressed")) !== "true")
    await mode.click()
  await expect(target).toBeVisible()
  await target.evaluate((element) => {
    const range = document.createRange()
    range.selectNodeContents(element)
    const selection = window.getSelection()
    selection?.removeAllRanges()
    selection?.addRange(range)
    element.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }))
  })
}

async function save(page: Page, content: string) {
  const form = page.getByRole("form", { name: "添加笔记" })
  await form.getByRole("textbox", { name: "笔记内容" }).fill(content)
  await form.getByRole("button", { name: "保存", exact: true }).click()
  await expect(form).toHaveCount(0)
}

test("real notes, persistent highlights, editing and original position", async ({
  page,
}, info) => {
  const shot = async (name: string) => {
    await page.screenshot({
      path: info.outputPath(name),
      animations: "disabled",
    })
  }
  await login(page)
  const originalViewport = page.viewportSize()
  await page.setViewportSize({ width: 1080, height: 900 })
  await expect(page.getByRole("button", { name: "划线笔记" })).toBeVisible()
  if (originalViewport) await page.setViewportSize(originalViewport)
  await expect(page.getByRole("tab", { name: pdf })).toBeVisible()
  await page.getByRole("tab", { name: pdf }).click()
  const number = page.getByLabel("当前页码")
  await expect(number).toBeEnabled()
  await number.fill("2")
  await number.press("Enter")
  await expect(number).toHaveValue("2")
  const phrase = page
    .locator('[data-pdf-page="2"]')
    .getByText("Evaluation protocol", { exact: true })
    .first()
  await expect(phrase).toHaveCSS("user-select", "none")
  await selectText(phrase, false)
  await expect(page.getByRole("form", { name: "添加笔记" })).toHaveCount(0)
  await selectText(phrase)
  await expect(page.getByRole("form", { name: "添加笔记" })).toBeVisible()
  await shot("01_pdf_note_selection.png")
  const pdfNote = "Phase 3 PDF recovery " + Date.now()
  await save(page, pdfNote)
  const mode = page.getByRole("button", { name: "划线笔记" })
  const highlight = page.locator('[data-pdf-sheet="2"] .ws-pdf-highlight')
  await expect(mode).toHaveAttribute("aria-pressed", "true")
  await expect(
    page.getByRole("button", { name: "查看原文笔记", exact: true }).first(),
  ).toBeVisible()
  await expect(highlight).toHaveCount(0)
  await selectText(phrase, false)
  await expect(page.getByRole("form", { name: "添加笔记" })).toBeVisible()
  await page.getByRole("button", { name: "关闭笔记", exact: true }).click()
  await expect(mode).toHaveAttribute("aria-pressed", "true")
  await mode.click()
  await expect(phrase).toHaveCSS("user-select", "none")
  await expect
    .poll(() =>
      page.evaluate(async (filename) => {
        const response = await fetch("/api/v1/workspace/documents", {
          headers: {
            Authorization: "Bearer " + localStorage.getItem("access_token"),
          },
        })
        const workspace = await response.json()
        return workspace.pinned?.find(
          (item: { document: { filename: string } }) =>
            item.document.filename === filename,
        )?.state.last_position?.page
      }, pdf),
    )
    .toBe(2)
  await page.reload()
  await expect(phrase).toBeVisible()
  const marker = page
    .locator('[data-pdf-sheet="2"]')
    .getByRole("button", { name: "查看原文笔记", exact: true })
  await expect(marker.first()).toBeVisible()
  await page.getByRole("button", { name: "下一页" }).click()
  await expect(number).toHaveValue("3")
  await expect(
    page.locator('[data-pdf-sheet="3"]').getByRole("button", {
      name: "查看原文笔记",
      exact: true,
    }),
  ).toHaveCount(0)
  await page.getByRole("button", { name: "上一页" }).click()
  await expect(marker.first()).toBeVisible()
  await page.getByRole("button", { name: "放大" }).click()
  await expect(marker.first()).toBeVisible()

  await marker.first().click()
  const panel = page.getByRole("complementary", { name: "我的笔记" })
  const row = panel.getByRole("article").filter({ hasText: pdfNote })
  await expect(row).toBeVisible()
  await expect(highlight.first()).toBeVisible()
  await panel.getByRole("button", { name: "关闭我的笔记" }).click()
  await expect(highlight).toHaveCount(0)
  await marker.first().click()
  await expect(row).toBeVisible()
  await shot("02_pdf_saved_note.png")
  await row.getByRole("button", { name: "编辑" }).click()
  await row
    .getByRole("textbox", { name: "编辑笔记内容" })
    .fill(pdfNote + " updated")
  await shot("06_edit_note.png")
  await row.getByRole("button", { name: "保存", exact: true }).click()
  await expect(
    row.getByText(pdfNote + " updated", { exact: true }),
  ).toBeVisible()
  await page.getByRole("button", { name: "下一页", exact: true }).click()
  await expect(number).toHaveValue("3")
  await row.getByRole("button", { name: "定位原文" }).click()
  await expect(number).toHaveValue("2")
  await expect(
    page.locator('[data-pdf-sheet="2"] .ws-pdf-marks span').first(),
  ).toBeVisible()
  await shot("07_jump_to_source.png")
  await row.getByRole("button", { name: "删除", exact: true }).click()
  await row.getByRole("button", { name: "确认删除" }).click()
  await expect(row).toHaveCount(0)
  await expect(marker).toHaveCount(0)
  await panel.getByRole("button", { name: "关闭我的笔记" }).click()

  await page.getByRole("tab", { name: word }).click()
  await selectText(page.getByRole("heading", { name: "研究方法记录" }))
  await save(page, "DOCX 段落笔记")
  await page.getByRole("button", { name: "查看原文笔记：研究方法记录" }).click()
  const paragraphNote = panel
    .getByRole("article")
    .filter({ hasText: "DOCX 段落笔记" })
  await paragraphNote.getByRole("button", { name: "定位原文" }).click()
  await expect(paragraphNote.getByText(/已定位到段落/)).toBeVisible()
  await panel.getByRole("button", { name: "关闭我的笔记" }).click()
  await selectText(page.getByRole("cell", { name: "目标", exact: true }))
  await save(page, "DOCX 表格笔记")
  await page.getByRole("button", { name: "查看原文笔记：目标" }).click()
  const tableNote = panel
    .getByRole("article")
    .filter({ hasText: "DOCX 表格笔记" })
  await expect(tableNote).toBeVisible()
  await expect(paragraphNote).toBeVisible()
  await shot("05_note_list.png")
  await tableNote.getByRole("button", { name: "定位原文" }).click()
  await expect(tableNote.getByText(/已定位到表格.*第 .* 列/)).toBeVisible()
  await shot("03_docx_note.png")
  await panel.getByRole("button", { name: "关闭我的笔记" }).click()

  await page.getByRole("tab", { name: markdown }).click()
  await page.getByRole("button", { name: "Markdown 源文" }).click()
  await selectText(page.locator(".ws-markdown-source").first())
  await page.route("**/api/v1/documents/*/notes", async (route) => {
    if (route.request().method() !== "POST") return route.continue()
    await route.fulfill({
      status: 409,
      json: {
        detail: {
          code: "anchor_stale",
          message: "Reading revision changed.",
        },
      },
    })
  })
  const form = page.getByRole("form", { name: "添加笔记" })
  await form
    .getByRole("textbox", { name: "笔记内容" })
    .fill("Markdown 源文笔记")
  await form.getByRole("button", { name: "保存", exact: true }).click()
  await expect(form.getByRole("alert")).toHaveText(
    "原文版本已变化。请重新定位或重新选择文字。",
  )
  await expect(form.getByRole("textbox", { name: "笔记内容" })).toHaveValue(
    "Markdown 源文笔记",
  )
  await page.unroute("**/api/v1/documents/*/notes")
  await save(page, "Markdown 源文笔记")
  await expect(
    page.locator(".ws-markdown-source .ws-note-mark").first(),
  ).toBeVisible()
  await shot("04_markdown_note.png")
  await page.getByRole("button", { name: "Markdown 预览" }).click()
  await page.getByRole("button", { name: "我的笔记", exact: true }).click()
  const markdownNote = panel
    .getByRole("article")
    .filter({ hasText: "Markdown 源文笔记" })
  await markdownNote.getByRole("button", { name: "定位原文" }).click()
  await expect(markdownNote.getByText(/已定位到源文第 .* 行/)).toBeVisible()
  await expect(
    page.getByRole("button", { name: "Markdown 预览" }),
  ).toBeVisible()
  await expect(
    page.locator(".ws-markdown-source .ws-note-mark").first(),
  ).toBeVisible()
})

test("switching account removes notes cached on the same public document", async ({
  page,
}) => {
  await login(page)
  const file = page.getByRole("button", { name: sharedMarkdown, exact: true })
  await file.click()
  const source = page.getByRole("heading", { name: "公共知识库指南" })
  await expect(source).toBeVisible()
  await page.getByRole("button", { name: "Markdown 源文" }).click()
  await selectText(page.locator(".ws-markdown-source").first())
  const content = "Reader A private " + Date.now()
  await save(page, content)
  await page.getByRole("button", { name: "我的笔记", exact: true }).click()
  const panel = page.getByRole("complementary", { name: "我的笔记" })
  await expect(panel.getByText(content, { exact: true })).toBeVisible()

  await page.getByRole("button", { name: "账号菜单" }).click()
  await page.getByRole("menuitem", { name: "切换账号" }).click()
  await expect(page.getByTestId("email-input")).toBeVisible()
  await login(page, observer)
  await file.click()
  await expect(source).toBeVisible()
  await page.getByRole("button", { name: "我的笔记", exact: true }).click()
  await expect(panel.getByText("点击「新建笔记」后选中原文。")).toBeVisible()
  await expect(panel.getByText(content, { exact: true })).toHaveCount(0)
  await expect(page.getByRole("button", { name: "查看此处笔记" })).toHaveCount(
    0,
  )
})
