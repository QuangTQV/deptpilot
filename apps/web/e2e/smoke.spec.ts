import { execFileSync } from "node:child_process";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

// Spec 10: login → upload invoice → review → approve → export; another department is denied.
const PASSWORD = process.env.SEED_PASSWORD ?? "";
const EMPLOYEE = "khanh.vt@deptpilot.example.com"; // Marketing employee: uploads
const ACCOUNTANT = "giang.hm@deptpilot.example.com"; // Accounting staff: reviews, exports
const OUTSIDER = "an.nv@deptpilot.example.com"; // HR employee: must be denied

async function login(page: Page, email: string) {
  await page.context().clearCookies();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Mật khẩu").fill(PASSWORD);
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await expect(page).toHaveURL(/\/approvals/);
}

function isoDay(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// Every day the signed-in user already has a leave request for (any status), via the API.
async function bookedDays(page: Page): Promise<Set<string>> {
  const days = new Set<string>();
  let cursor = "";
  for (;;) {
    const res = await page.request.get(`/api/hr/leaves?limit=100${cursor ? `&before=${encodeURIComponent(cursor)}` : ""}`);
    expect(res.ok()).toBeTruthy();
    const body = (await res.json()) as {
      items: { start_date: string; end_date: string; status: string }[];
      next_cursor: string | null;
    };
    for (const item of body.items) {
      if (["rejected", "cancelled"].includes(item.status)) continue;
      const day = new Date(`${item.start_date}T00:00:00`);
      const end = new Date(`${item.end_date}T00:00:00`);
      for (; day <= end; day.setDate(day.getDate() + 1)) days.add(isoDay(day));
    }
    if (!body.next_cursor) return days;
    cursor = body.next_cursor;
  }
}

async function confirmNewest(page: Page) {
  await page.goto("/approvals");
  const row = page.getByTestId("approval-row").first();
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Xác nhận" }).click();
}

test("invoice: upload, review, approve, export; other department denied", async ({ page }) => {
  test.skip(!PASSWORD, "SEED_PASSWORD is required");
  const pdf = path.join(test.info().outputDir, "invoice.pdf");
  const repo = path.resolve(__dirname, "../../..");
  execFileSync("uv", ["run", "--project", "apps/api", "python", "scripts/make_e2e_invoice.py", pdf],
    { cwd: repo, stdio: "inherit" });

  // 1. An employee uploads the invoice; it gets read in the background.
  await login(page, EMPLOYEE);
  await page.goto("/invoices");
  await page.getByLabel("File hóa đơn").setInputFiles(pdf);
  const uploaded = page.waitForResponse((r) =>
    r.url().endsWith("/api/accounting/invoices") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Tải lên" }).click();
  const { id: invoiceId } = await (await uploaded).json();
  await expect(page.getByText("Đã nhận hóa đơn")).toBeVisible();
  await expect(page.locator(`a[href="/invoices/${invoiceId}"]`)).toBeVisible();
  const invoiceUrl = `/invoices/${invoiceId}`;

  // The employee may see it but cannot approve it.
  await page.goto(invoiceUrl);
  await expect(page.getByRole("button", { name: "Duyệt" })).toHaveCount(0);

  // 2. The accountant reviews: extracted fields next to the original, then approves.
  await login(page, ACCOUNTANT);
  await page.goto(invoiceUrl);
  await expect(page.getByText(/validated|needs_review/).first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByLabel(/Số hóa đơn/)).not.toHaveValue("");
  // The original must be frameable by our own page and render in the browser's PDF viewer
  // (a CSP of default-src 'none' alone, i.e. object-src 'none', left this pane blank).
  const original = await page.request.get(`/api/accounting/invoices/${invoiceId}/file`);
  expect(original.status()).toBe(200);
  expect(original.headers()["x-frame-options"] ?? "SAMEORIGIN").toBe("SAMEORIGIN");
  expect(original.headers()["content-security-policy"]).toContain("frame-ancestors 'self'");
  expect(original.headers()["content-security-policy"]).toContain("object-src 'self'");
  await page.getByRole("button", { name: "Duyệt" }).click();
  await expect(page.getByText("xác nhận trong Hộp duyệt")).toBeVisible();
  await confirmNewest(page);
  await expect(page.getByRole("status")).toBeVisible();
  await page.goto(invoiceUrl);
  await expect(page.getByText("approved").first()).toBeVisible();

  // 3. Export: request, confirm, download.
  await page.goto("/invoices");
  await page.getByRole("button", { name: "Xuất CSV" }).click();
  await expect(page.getByText("xác nhận trong Hộp duyệt")).toBeVisible();
  await confirmNewest(page);
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Tải file" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/\.csv$/);

  // 4. Someone from another department is denied, by the API and in the UI.
  await login(page, OUTSIDER);
  const id = invoiceUrl.split("/").pop();
  const api = await page.request.get(`/api/accounting/invoices/${id}`);
  expect([403, 404]).toContain(api.status());
  await page.goto(invoiceUrl);
  await expect(page.getByText(/không có quyền|Không tìm thấy/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Bài nháp" })).toHaveCount(0);
  expect((await page.request.get("/api/marketing/drafts")).status()).toBe(403);
});

test("HR: chat answers, a leave request needs confirmation and HR approval", async ({ page }) => {
  test.skip(!PASSWORD, "SEED_PASSWORD is required");
  await login(page, "nam.ta@deptpilot.example.com"); // IT employee
  await page.goto("/chat");
  await page.getByLabel("Tin nhắn").fill("Tôi còn mấy ngày phép?");
  await page.getByRole("button", { name: "Gửi" }).click();
  await expect(page.getByText(/còn lại/)).toBeVisible({ timeout: 30_000 });

  // A weekday at least 3 weeks out (past the notice period) that this employee has not
  // already booked: repeated runs on the same database must not collide with old requests.
  const booked = await bookedDays(page);
  const d = new Date();
  d.setDate(d.getDate() + 21 + Math.floor(Math.random() * 60));
  while ([0, 6].includes(d.getDay()) || booked.has(isoDay(d))) d.setDate(d.getDate() + 1);
  const day = `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}/${d.getFullYear()}`;
  await page.getByLabel("Tin nhắn").fill(`Cho tôi nghỉ ngày ${day} vì việc gia đình`);
  await page.getByRole("button", { name: "Gửi" }).click();
  const card = page.getByTestId("chat-approval").last();
  await expect(card).toBeVisible({ timeout: 30_000 });
  await card.getByRole("button", { name: "Xác nhận" }).click();
  await expect(page.getByText(/Đã gửi đơn nghỉ/)).toBeVisible();
  await expect(card.getByRole("button", { name: "Xác nhận" })).toHaveCount(0);

  await login(page, "binh.tt@deptpilot.example.com"); // HR staff
  await page.goto("/leaves");
  const row = page.getByRole("row").filter({ hasText: day });
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Duyệt" }).click();
  await expect(row).toHaveCount(0); // leaves the "waiting" filter
  await page.getByLabel("Trạng thái").selectOption("approved");
  await expect(page.getByRole("row").filter({ hasText: day }).filter({ hasText: "approved" })).toBeVisible();

  // The employee cancels it in chat by naming the date (and so returns the days: repeated
  // runs on one database would otherwise use up the year's balance).
  await login(page, "nam.ta@deptpilot.example.com");
  await page.goto("/chat");
  await page.getByLabel("Tin nhắn").fill(`Hủy đơn nghỉ ngày ${day}`);
  await page.getByRole("button", { name: "Gửi" }).click();
  const cancelCard = page.getByTestId("chat-approval").last();
  await expect(cancelCard).toContainText(`Hủy đơn nghỉ ${day}`, { timeout: 30_000 });
  await cancelCard.getByRole("button", { name: "Xác nhận" }).click();
  await expect(page.getByText(/Đã hủy đơn nghỉ/)).toBeVisible();
});

test("Marketing: violations are highlighted; draft is approved and scheduled", async ({ page }) => {
  test.skip(!PASSWORD, "SEED_PASSWORD is required");
  await login(page, "linh.bt@deptpilot.example.com"); // staff
  await page.goto("/drafts");
  await page.getByLabel("Tiêu đề").fill(`E2E ${Date.now()}`);
  await page.getByLabel("Nội dung").fill("deptpilot là giải pháp tốt nhất");
  await page.getByRole("button", { name: "Tạo và kiểm tra" }).click();
  await expect(page.getByTestId("draft-violations")).toContainText("BANNED_PHRASE");
  await expect(page.getByTestId("draft-preview").locator("mark")).toHaveCount(2);

  await page.getByLabel("Nội dung").fill("DeptPilot giúp phòng ban làm việc gọn hơn. #DeptPilot");
  await page.getByRole("button", { name: "Lưu & kiểm tra" }).click();
  await expect(page.getByTestId("draft-violations")).toContainText("Không có lỗi");
  const url = page.url();
  await page.getByRole("button", { name: "Nộp duyệt" }).click();
  await confirmNewest(page);

  await login(page, "minh.nd@deptpilot.example.com"); // manager
  await page.goto(url);
  await page.getByRole("button", { name: "Duyệt", exact: true }).click();
  await confirmNewest(page);
  await page.goto(url);
  const when = new Date(Date.now() + 3600_000);
  const local = new Date(when.getTime() - when.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  await page.getByLabel("Đăng lúc").fill(local);
  await page.getByRole("button", { name: "Hẹn giờ" }).click();
  await confirmNewest(page);
  await page.goto(url);
  await expect(page.getByText("scheduled").first()).toBeVisible();
});
