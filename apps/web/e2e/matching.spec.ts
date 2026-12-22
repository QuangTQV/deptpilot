import { execFileSync } from "node:child_process";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

// Order (accounting) → receipt (Marketing) → invoice that overcharges → manager's exception.
const PASSWORD = process.env.SEED_PASSWORD ?? "";

async function login(page: Page, user: string) {
  await page.context().clearCookies();
  await page.goto("/login");
  await page.getByLabel("Email").fill(`${user}@deptpilot.example.com`);
  await page.getByLabel("Mật khẩu").fill(PASSWORD);
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await expect(page).toHaveURL(/\/approvals/);
}

test("three-way match: overcharge is caught, only a manager accepts it", async ({ page }) => {
  test.skip(!PASSWORD, "SEED_PASSWORD is required");
  const po = `PO-E2E-${Date.now()}`;

  await login(page, "giang.hm"); // accounting staff
  await page.goto("/orders");
  await page.getByLabel("Số đơn").fill(po);
  await page.getByLabel("Phòng đặt hàng").selectOption("MARKETING");
  await page.getByLabel("Nhà cung cấp", { exact: true }).fill("CÔNG TY TNHH VĂN PHÒNG PHẨM MINH AN");
  await page.getByLabel("MST nhà cung cấp").fill("0101234567");
  await page.getByLabel("Mặt hàng 1").fill("Giấy in A4 Double A 70gsm");
  await page.getByLabel("Số lượng 1").fill("5");
  await page.getByLabel("Đơn giá 1").fill("85000");
  await page.getByRole("button", { name: "Tạo đơn" }).click();
  await expect(page.getByText(`Đã tạo đơn ${po}`)).toBeVisible();
  await page.getByRole("link", { name: po }).click();
  await expect(page.getByText("người tạo đơn không tự xác nhận được")).toBeVisible();
  const orderUrl = page.url();

  await login(page, "linh.bt"); // Marketing staff confirms that 3 of 5 arrived
  await page.goto(orderUrl);
  await page.getByLabel("Nhận Giấy in A4 Double A 70gsm").fill("3");
  await page.getByRole("button", { name: "Xác nhận đã nhận" }).click();
  await expect(page.getByText("Đã ghi nhận hàng về")).toBeVisible();

  // The supplier bills 4 at 90 000 under its own name: 1 not received + 3 × 5 000 too much.
  const pdf = path.join(test.info().outputDir, "invoice.pdf");
  execFileSync("uv", ["run", "--project", "apps/api", "python", "scripts/make_e2e_invoice.py", pdf,
    "--po", po, "--seller-tax-code", "0101234567", "--line", "Giay A4 Double A 70 gsm|4|90000"],
    { cwd: path.resolve(__dirname, "../../.."), stdio: "inherit" });
  await login(page, "khanh.vt");
  await page.goto("/invoices");
  await page.getByLabel("File hóa đơn").setInputFiles(pdf);
  const uploaded = page.waitForResponse((r) =>
    r.url().endsWith("/api/accounting/invoices") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Tải lên" }).click();
  const { id } = await (await uploaded).json();

  await login(page, "giang.hm");
  await page.goto(`/invoices/${id}`);
  const match = page.getByTestId("invoice-match");
  await expect(match).toContainText("Nguy cơ trả dư 105.000", { timeout: 60_000 });
  await expect(match).toContainText("PO_PRICE_OVER");
  await expect(match).toContainText("PO_QTY_OVER_RECEIVED");
  await page.getByRole("button", { name: "Duyệt", exact: true }).click();
  await expect(page.getByText("Còn lỗi phải sửa trước khi duyệt")).toBeVisible();

  await login(page, "hai.dq"); // accounting manager
  await page.goto(`/invoices/${id}`);
  const accept = page.getByRole("button", { name: "Duyệt ngoại lệ" });
  await expect(accept).toBeDisabled();
  await page.getByLabel("Lý do chấp nhận chênh lệch với đơn hàng").fill("Đã thống nhất giá mới với nhà cung cấp");
  await accept.click();
  await expect(page.getByText("xác nhận trong Hộp duyệt")).toBeVisible();
  await page.goto("/approvals");
  const row = page.getByTestId("approval-row").first();
  await expect(row).toContainText("Đã thống nhất giá mới");
  await row.getByRole("button", { name: "Xác nhận" }).click();
  await expect(page.getByRole("status")).toBeVisible();
  await page.goto(`/invoices/${id}`);
  await expect(page.getByText("approved").first()).toBeVisible();
});
