import { readFileSync, writeFileSync } from "node:fs"
import path from "node:path"
import { expect, type Page, test } from "@playwright/test"

type Role = "admin" | "reader" | "observer"
const pdf = "Thermal Sentinel.pdf"
const word = "Spectral Sentinel.docx"
const md = "Topology Sentinel.md"

function credentials() {
  if (process.env.PHASE6_REAL !== "1")
    throw new Error("Explicit real-model mode required.")
  const file = process.env.PHASE6_ACCOUNTS ?? ""
  if (!file.startsWith("/data/adpp-dev-phase6/"))
    throw new Error("Use isolated synthetic accounts.")
  return JSON.parse(readFileSync(file, "utf8")) as Record<
    Role | `${Role}_password`,
    string
  >
}

async function login(page: Page, role: Role) {
  const account = credentials()
  await page.goto("/login")
  await page.getByTestId("email-input").fill(account[role])
  await page.getByTestId("password-input").fill(account[`${role}_password`])
  await page.locator('form button[type="submit"]').click()
  await expect(page.getByRole("heading", { name: "AI 助手" })).toBeVisible()
}

async function switchUser(page: Page, role: Role) {
  await page.getByRole("button", { name: "账号菜单" }).click()
  await page.getByRole("menuitem", { name: "切换账号" }).click()
  await login(page, role)
}

async function authorizedRead(page: Page, url: string) {
  return page.evaluate(async (target) => {
    const response = await fetch(target, {
      headers: {
        Authorization: `Bearer ${localStorage.getItem("access_token")}`,
      },
    })
    return { status: response.status, data: await response.json() }
  }, url)
}

async function upload(page: Page, file: string, isPublic: boolean) {
  await page
    .getByLabel("文档库", { exact: true })
    .getByRole("button", { name: "上传文档", exact: true })
    .click()
  const dialog = page.getByRole("dialog", { name: "上传文档" })
  if (isPublic) await dialog.getByRole("combobox").selectOption("public")
  await dialog
    .locator('input[type="file"]')
    .setInputFiles(path.join(process.env.PHASE6_CORPUS ?? "", file))
  const uploaded = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/v1/documents/upload") &&
      response.request().method() === "POST",
  )
  await dialog.getByRole("button", { name: "上传文档", exact: true }).click()
  const response = await uploaded
  expect(response.status()).toBe(202)
  const job = await response.json()
  const start = Date.now()
  await expect
    .poll(
      async () => {
        const result = await authorizedRead(
          page,
          `/api/v1/documents/${job.document_id}`,
        )
        return [result.data.status, result.data.rag_index_status]
      },
      { timeout: 70_000, intervals: [500, 1000, 1500] },
    )
    .toEqual(["succeeded", "ready"])
  return {
    filename: file,
    document_id: job.document_id,
    task_id: job.task_id,
    wait_ms: Date.now() - start,
  }
}

async function search(page: Page, query: string) {
  const received = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/v1/agent/search") &&
      response.request().method() === "POST",
    { timeout: 75_000 },
  )
  await page.getByRole("textbox", { name: "搜索问题" }).fill(query)
  await page.getByRole("button", { name: "提交检索" }).click()
  const response = await received
  expect(response.status()).toBe(200)
  return response.json()
}

async function verifyAdaptiveLocate(
  page: Page,
  outputPath: (name: string) => string,
) {
  await page.getByLabel("匹配方式").selectOption("adaptive")
  await page
    .getByRole("textbox", { name: "文件定位条件" })
    .fill(
      "Find the document that uses a Fourier transform to identify periodic bearing vibration. Search for Fourier transform.",
    )
  const received = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/v1/agent/locate") &&
      response.request().method() === "POST",
    { timeout: 75_000 },
  )
  await page.getByRole("button", { name: "提交检索" }).click()
  const response = await received
  expect(response.status()).toBe(200)
  const run = await response.json()
  writeFileSync(
    outputPath("adaptive-locate.json"),
    JSON.stringify(run, null, 2),
  )
  expect(run.result.status).toBe("ok")
  expect(
    run.result.documents.map(
      (file: { location: { filename: string } }) => file.location.filename,
    ),
  ).toContain(word)
}

async function verifyRefusalAndIsolation(
  page: Page,
  thermalId: string,
  comparisonId: string,
  outputPath: (name: string) => string,
) {
  await page.getByRole("button", { name: "智能搜索", exact: true }).click()
  const refusal = await search(
    page,
    "这些 Sentinel 报告是否公布了 2035 年火星仓库的存货数量？",
  )
  writeFileSync(outputPath("refusal.json"), JSON.stringify(refusal, null, 2))
  expect(refusal.result.status).toBe("insufficient_evidence")
  await expect(
    page.getByText("当前检索范围内证据不足，无法给出可信结果。"),
  ).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({
    path: outputPath("05_real_refusal.png"),
    animations: "disabled",
  })

  await switchUser(page, "observer")
  expect(
    (await authorizedRead(page, `/api/v1/documents/${thermalId}`)).status,
  ).toBe(404)
  expect(
    (await authorizedRead(page, `/api/v1/agent/runs/${comparisonId}`)).status,
  ).toBe(404)
  await page.getByRole("link", { name: "Agent 记录" }).click()
  await expect(page.getByText("暂无检索记录。")).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({
    path: outputPath("06_account_isolation.png"),
    animations: "disabled",
  })
}

const resumeEvidence = process.env.PHASE6_RESUME_EVIDENCE

test("real browser ingestion, BGE index, DeepSeek, exact citations and identity", async ({
  page,
}, info) => {
  test.skip(
    !!resumeEvidence,
    "Use the existing indexed corpus and accepted search evidence.",
  )
  const shot = async (name: string) => {
    await page.evaluate(() => document.fonts.ready)
    await page.screenshot({
      path: info.outputPath(name),
      animations: "disabled",
    })
  }
  await login(page, "admin")
  const spectrum = await upload(page, word, true)
  const topology = await upload(page, md, true)
  await switchUser(page, "reader")
  const thermal = await upload(page, pdf, false)
  const uploads = [thermal, spectrum, topology]
  writeFileSync(
    info.outputPath("uploads.json"),
    JSON.stringify(uploads, null, 2),
  )
  await expect(page.getByRole("tab", { name: pdf })).toBeVisible()
  await shot("01_real_uploads.png")

  await page.getByRole("tab", { name: pdf }).click()
  await page.getByRole("button", { name: "划线笔记" }).click()
  const selected = page
    .locator(".textLayer span")
    .filter({ hasText: "Thermal Sentinel" })
    .first()
  await expect(selected).toBeVisible()
  await selected.evaluate((element) => {
    const range = document.createRange()
    range.selectNodeContents(element)
    const selection = window.getSelection()
    selection?.removeAllRanges()
    selection?.addRange(range)
    element.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }))
  })
  const form = page.getByRole("form", { name: "添加笔记" })
  await form
    .getByRole("textbox", { name: "笔记内容" })
    .fill("NOTE PHASE SIX PRIVATE MARKER")
  await form.getByRole("button", { name: "保存", exact: true }).click()
  await expect(form).toHaveCount(0)
  await page.getByRole("button", { name: "文件定位", exact: true }).click()
  await page.getByLabel("匹配方式").selectOption("literal")
  await page
    .getByRole("textbox", { name: "文件定位条件" })
    .fill("NOTE PHASE SIX PRIVATE MARKER")
  await page.getByRole("button", { name: "提交检索" }).click()
  await expect(
    page.getByText("当前检索范围内证据不足，无法给出可信结果。"),
  ).toBeVisible()
  await page.getByRole("button", { name: "智能搜索", exact: true }).click()

  const comparison = await search(
    page,
    "先用语义检索读取三份 Sentinel 报告，再按需用关键词补查。比较 Thermal Sentinel、Spectral Sentinel 和 Topology Sentinel 的三种机制，每份报告至少引用一次。",
  )
  writeFileSync(
    info.outputPath("comparison.json"),
    JSON.stringify(comparison, null, 2),
  )
  expect(comparison.result.status).toBe("ok")
  expect(
    new Set(
      comparison.result.citations.map(
        (item: { location: { document_id: string } }) =>
          item.location.document_id,
      ),
    ),
  ).toEqual(new Set(uploads.map((item) => item.document_id)))
  expect(
    comparison.trace.some(
      (item: { tool_name: string; status: string }) =>
        item.tool_name === "semantic_search" && item.status === "ok",
    ),
  ).toBe(true)
  expect(JSON.stringify(comparison)).not.toContain(
    "NOTE PHASE SIX PRIVATE MARKER",
  )
  await expect(page.getByRole("heading", { name: "综合回答" })).toBeVisible()
  await shot("02_real_comparison.png")
  const firstPdf = comparison.result.citations.find(
    (item: { location: { filename: string } }) =>
      item.location.filename === pdf,
  )
  expect(firstPdf.location.anchor).toBeTruthy()
  await page.getByRole("button", { name: word, exact: true }).first().click()
  await page
    .getByRole("button", { name: `打开原文 ${pdf} 第 1 页` })
    .first()
    .click()
  await expect(page.getByRole("tab", { name: pdf })).toHaveAttribute(
    "aria-selected",
    "true",
  )
  await expect(
    page.locator(".ws-pdf-marks span[aria-hidden='true']").first(),
  ).toBeVisible()
  await shot("03_real_citation.png")

  const fact = await search(
    page,
    "Thermal Sentinel 的报告说明温度高于多少摄氏度时发出告警？仅根据原文回答。",
  )
  writeFileSync(info.outputPath("fact.json"), JSON.stringify(fact, null, 2))
  expect(fact.result.status).toBe("ok")
  expect(fact.result.answer).toContain("70")

  await page.getByRole("button", { name: "文件定位", exact: true }).click()
  await page.getByLabel("匹配方式").selectOption("literal")
  await page.getByRole("textbox", { name: "文件定位条件" }).fill("Ablation")
  await page.getByRole("button", { name: "提交检索" }).click()
  await expect(
    page.getByRole("heading", { name: "匹配文件（2）" }),
  ).toBeVisible()
  await shot("04_real_locate.png")

  await verifyRefusalAndIsolation(
    page,
    thermal.document_id,
    comparison.id,
    (name) => info.outputPath(name),
  )
  await switchUser(page, "reader")
  await page.getByRole("button", { name: "文件定位", exact: true }).click()
  await verifyAdaptiveLocate(page, (name) => info.outputPath(name))
})

test("finish real refusal, identity isolation and adaptive locate without repeating uploads", async ({
  page,
}, info) => {
  test.skip(!resumeEvidence, "Only resume a previous approved run.")
  if (!resumeEvidence?.startsWith("/data/adpp-dev-phase6/")) {
    throw new Error("Use the previous isolated browser evidence.")
  }
  const uploads = JSON.parse(
    readFileSync(path.join(resumeEvidence, "uploads.json"), "utf8"),
  ) as { filename: string; document_id: string }[]
  const thermal = uploads.find((item) => item.filename === pdf)
  const comparison = JSON.parse(
    readFileSync(path.join(resumeEvidence, "comparison.json"), "utf8"),
  )
  if (!thermal || comparison.result.status !== "ok") {
    throw new Error("The existing corpus and checked comparison are required.")
  }
  await login(page, "reader")
  expect(
    (await authorizedRead(page, `/api/v1/agent/runs/${comparison.id}`)).status,
  ).toBe(200)
  await verifyRefusalAndIsolation(
    page,
    thermal.document_id,
    comparison.id,
    (name) => info.outputPath(name),
  )
  await switchUser(page, "reader")
  await page.getByRole("button", { name: "文件定位", exact: true }).click()
  await verifyAdaptiveLocate(page, (name) => info.outputPath(name))
})
