import { expect, test, type Page } from "@playwright/test";

// Spec 15: every module's dashboard page is exercised at least once. smoke.spec.ts covers
// invoices, chat/leaves and drafts; this file covers the remaining pages and one denial.
const PASSWORD = process.env.SEED_PASSWORD ?? "";

async function login(page: Page, email: string) {
  await page.context().clearCookies();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Mật khẩu").fill(PASSWORD);
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await expect(page).toHaveURL(/\/approvals/);
}

test.beforeEach(() => {
  test.skip(!PASSWORD, "SEED_PASSWORD is required");
});

test("HR policy documents: upload a draft policy and see it listed", async ({ page }) => {
  await login(page, "cuong.lv@deptpilot.example.com"); // HR manager
  await page.goto("/documents");
  const stamp = Date.now();
  const title = `E2E chính sách ${stamp}`;
  await page.getByLabel("Tiêu đề").fill(title);
  await page.getByLabel("Chủ đề (chữ thường, a-z0-9_)").fill(`e2e_${stamp}`);
  await page.getByLabel(/^File/).setInputFiles({
    name: "policy.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(`# ${title}\n\n## Phạm vi\n\nÁp dụng cho nhân viên thử nghiệm.\n`),
  });
  await page.getByRole("button", { name: "Tải lên" }).click();
  await expect(page.getByText(title)).toBeVisible({ timeout: 30_000 });
});

test("Campaign analytics: a CSV gives totals, a checked narrative and ROAS", async ({ page }) => {
  await login(page, "minh.nd@deptpilot.example.com"); // Marketing manager
  await page.goto("/campaigns");
  const rows = ["campaign,channel,date,impressions,clicks,cost,conversions,revenue"];
  for (let day = 1; day <= 14; day++) {
    const date = `2026-11-${String(day).padStart(2, "0")}`;
    rows.push(`Tết,facebook,${date},${1000 + day * 10},${50 + day},${200000 + day * 1000},${3 + (day % 3)},${900000 + day * 5000}`);
    rows.push(`Hè,google,${date},${800 + day * 5},${30 + day},${150000},${2},${400000}`);
  }
  await page.getByLabel("File CSV").setInputFiles({
    name: "campaign.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(rows.join("\n") + "\n"),
  });
  await page.getByRole("button", { name: "Phân tích" }).click();
  await expect(page.getByText("Nhận xét")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("ROAS theo chiến dịch").first()).toBeVisible();
  await expect(page.getByText(/^Kỳ 2026-11-/)).toBeVisible();
});

test("Sandbox feed page renders for marketing", async ({ page }) => {
  await login(page, "minh.nd@deptpilot.example.com");
  await page.goto("/feed");
  await expect(page.getByRole("heading", { name: /Bảng tin/ })).toBeVisible();
});

test("Admin: users, link code and a verified audit chain", async ({ page }) => {
  await login(page, "admin@deptpilot.example.com");
  await page.goto("/admin");
  await expect(page.getByText("binh.tt@deptpilot.example.com")).toBeVisible();
  await page.getByRole("button", { name: "Tạo mã" }).click();
  await expect(page.locator("p.font-mono")).toHaveText(/^[A-Z0-9]{6,}$/);

  await page.goto("/audit");
  await expect(page.getByText(/Chuỗi hash nguyên vẹn/)).toBeVisible({ timeout: 30_000 });
  await page.getByLabel("Lọc theo action").fill("login");
  await expect(page.getByRole("cell", { name: "login", exact: true }).first()).toBeVisible();
});

test("An employee cannot read the audit log, even by URL", async ({ page }) => {
  await login(page, "an.nv@deptpilot.example.com"); // HR employee
  await expect(page.getByRole("link", { name: "Nhật ký audit" })).toHaveCount(0);
  const res = await page.request.get("/api/audit?limit=1");
  expect(res.status()).toBe(403);
  await page.goto("/audit");
  await expect(page.getByText(/quyền|forbidden/i).first()).toBeVisible();
});
