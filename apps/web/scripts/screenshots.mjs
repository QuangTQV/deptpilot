// Capture README screenshots of the dashboard and the provisioned Grafana dashboards.
// Usage (stack running, seeded):  set -a; . ../../.env; set +a; node scripts/screenshots.mjs
import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "@playwright/test";

const OUT = path.resolve(import.meta.dirname, "../../../docs/screenshots");
const WEB = process.env.BASE_URL ?? `http://127.0.0.1:${process.env.WEB_PORT ?? 3002}`;
const GRAFANA = `http://127.0.0.1:${process.env.GRAFANA_PORT ?? 3001}`;
mkdirSync(OUT, { recursive: true });

// Full Chromium (not the headless shell) so the invoice PDF renders in its viewer.
const browser = await chromium.launch({ channel: "chromium" });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });

async function login(email) {
  await page.context().clearCookies();
  await page.goto(`${WEB}/login`);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Mật khẩu").fill(process.env.SEED_PASSWORD ?? "");
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await page.waitForURL(/\/approvals/);
}

async function shot(url, file, wait = 1500) {
  await page.goto(url);
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(wait);
  await page.screenshot({ path: path.join(OUT, file), fullPage: false });
  console.log("wrote", file);
}

// Login page (before any session).
await page.context().clearCookies();
await shot(`${WEB}/login`, "web-login.png", 500);


// ---- Demo data so list pages are not empty (synthetic; all accounts come from `make seed`).
function vnDay(offset) {
  const d = new Date();
  d.setDate(d.getDate() + offset + Math.floor(Math.random() * 30));
  while ([0, 6].includes(d.getDay())) d.setDate(d.getDate() + 1);
  return `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}/${d.getFullYear()}`;
}
async function chat(text) {
  await page.getByLabel("Tin nhắn").fill(text);
  await page.getByRole("button", { name: "Gửi" }).click();
}
const reasons = ["việc gia đình", "khám sức khỏe định kỳ", "về quê dự đám cưới", "giải quyết việc cá nhân"];
for (const [i, who] of ["dung.pt", "khanh.vt", "nam.ta", "giang.hm"].entries()) {
  await login(`${who}@deptpilot.example.com`);
  await page.goto(`${WEB}/chat`);
  const cards = page.getByTestId("chat-approval");
  const before = await cards.count();
  await chat(`Cho tôi nghỉ ngày ${vnDay(60 + i * 35)} vì ${reasons[i]}`);
  try {
    await cards.nth(before).waitFor({ timeout: 30_000 });
    await cards.nth(before).getByRole("button", { name: "Xác nhận" }).click();
    await page.getByText(/Đã gửi đơn nghỉ/).last().waitFor({ timeout: 15_000 });
  } catch {
    console.log("leave for", who, "not created (date taken or balance)");
  }
}

// HR employee: balance, a policy question with citation, then a leave request left awaiting confirmation.
await login("an.nv@deptpilot.example.com");
await page.goto(`${WEB}/chat`);
await chat("Tôi còn mấy ngày phép?");
await page.getByText(/còn lại/).last().waitFor({ timeout: 30_000 });
await chat("Đi muộn bao nhiêu lần thì bị trừ lương?");
await page.waitForTimeout(6000);
await chat(`Cho tôi nghỉ ngày ${vnDay(200)} vì việc gia đình`);
await page.getByTestId("chat-approval").last().waitFor({ timeout: 30_000 });
await page.waitForTimeout(800);
await page.screenshot({ path: path.join(OUT, "web-chat.png") });
console.log("wrote web-chat.png");
await shot(`${WEB}/approvals`, "web-approvals.png");

await login("cuong.lv@deptpilot.example.com"); // HR manager
await shot(`${WEB}/leaves`, "web-leaves.png");
await login("binh.tt@deptpilot.example.com"); // HR staff
await shot(`${WEB}/documents`, "web-documents.png");
await login("linh.bt@deptpilot.example.com"); // marketing staff
await page.goto(`${WEB}/drafts`);
await page.waitForLoadState("networkidle");
// A draft with brand-rule violations, opened so the highlights show.
const res = await page.request.post(`${WEB}/api/marketing/drafts`, {
  data: {
    channel: "facebook",
    title: "Ra mắt tính năng duyệt hóa đơn",
    body: "deptpilot là giải pháp tốt nhất thị trường, giúp tiết kiệm 50% thời gian xử lý hóa đơn! 🚀🔥💯🎉 #AI #HR #KeToan #Marketing #SaaS #Startup",
  },
});
if (res.ok()) {
  const draft = await res.json();
  await shot(`${WEB}/drafts/${draft.id}`, "web-draft-violations.png");
} else {
  console.log("draft create failed", res.status(), await res.text());
}
// Two clean posts: staff submits, manager approves, scheduled one minute ahead; beat publishes them.
async function confirmNewest() {
  await page.goto(`${WEB}/approvals`);
  const row = page.getByTestId("approval-row").first();
  await row.waitFor();
  await row.getByRole("button", { name: "Xác nhận" }).click();
  await page.waitForTimeout(800);
}
const posts = [
  ["Mẹo duyệt nghỉ phép", "Nghỉ phép chỉ cần nhắn một câu cho trợ lý, quản lý duyệt trên DeptPilot trong vài giây. #DeptPilot #HR"],
  ["Hóa đơn không còn thất lạc", "DeptPilot đọc hóa đơn, kiểm tra tổng tiền và mã số thuế trước khi kế toán duyệt. #DeptPilot"],
];
for (const [title, body] of posts) {
  await login("linh.bt@deptpilot.example.com");
  await page.goto(`${WEB}/drafts`);
  await page.getByLabel("Tiêu đề").fill(title);
  await page.getByLabel("Nội dung").fill(body);
  await page.getByRole("button", { name: "Tạo và kiểm tra" }).click();
  await page.getByTestId("draft-violations").getByText("Không có lỗi").waitFor();
  const url = page.url();
  await page.getByRole("button", { name: "Nộp duyệt" }).click();
  await confirmNewest();
  await login("minh.nd@deptpilot.example.com");
  await page.goto(url);
  await page.getByRole("button", { name: "Duyệt", exact: true }).click();
  await confirmNewest();
  await page.goto(url);
  const when = new Date(Date.now() + 60_000);
  const local = new Date(when.getTime() - when.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  await page.getByLabel("Đăng lúc").fill(local);
  await page.getByRole("button", { name: "Hẹn giờ" }).click();
  await confirmNewest();
}
await login("linh.bt@deptpilot.example.com");
for (let i = 0; i < 20; i++) {
  await page.goto(`${WEB}/feed`);
  await page.waitForLoadState("networkidle");
  if ((await page.getByText("#DeptPilot", { exact: false }).count()) >= posts.length) break;
  await page.waitForTimeout(10_000);
}
await shot(`${WEB}/feed`, "web-feed.png");
await page.goto(`${WEB}/campaigns`);
const rows = ["campaign,channel,date,impressions,clicks,cost,conversions,revenue"];
for (let day = 1; day <= 28; day++) {
  const date = `2026-11-${String(day).padStart(2, "0")}`;
  rows.push(`Black Friday,facebook,${date},${12000 + day * 310},${420 + day * 9},${2400000 + day * 35000},${18 + (day % 5)},${9800000 + day * 120000}`);
  rows.push(`Tuyển dụng Q4,google,${date},${8000 + day * 120},${260 + day * 4},${1800000},${6 + (day % 3)},${3100000}`);
  rows.push(`Webinar HR,zalo,${date},${5000 + day * 60},${140 + day * 2},${900000},${4 + (day % 4)},${2600000}`);
}
await page.getByLabel("File CSV").setInputFiles({ name: "campaign.csv", mimeType: "text/csv", buffer: Buffer.from(rows.join("\n") + "\n") });
await page.getByRole("button", { name: "Phân tích" }).click();
await page.getByText("Nhận xét").waitFor({ timeout: 30_000 });
await page.waitForTimeout(1200);
await page.screenshot({ path: path.join(OUT, "web-campaigns.png"), fullPage: true });
console.log("wrote web-campaigns.png");

// Invoices: an employee uploads a few generated ones (each run of the generator picks a new number).
await login("dung.pt@deptpilot.example.com");
const repo = path.resolve(import.meta.dirname, "../../..");
for (let i = 0; i < 4; i++) {
  const pdf = path.join(os.tmpdir(), `dp-shot-invoice-${i}.pdf`);
  execFileSync("uv", ["run", "--project", "apps/api", "python", "scripts/make_e2e_invoice.py", pdf], { cwd: repo });
  await page.goto(`${WEB}/invoices`);
  await page.getByLabel("File hóa đơn").setInputFiles(pdf);
  await page.getByRole("button", { name: "Tải lên" }).click();
  await page.getByText("Đã nhận hóa đơn").waitFor();
  await page.waitForTimeout(1100);
}
// One that bills the seeded order PO-2026-001: 8 reams of 80gsm (6 arrived), toner above the price.
{
  const pdf = path.join(os.tmpdir(), "dp-shot-po.pdf");
  execFileSync("uv", ["run", "--project", "apps/api", "python", "scripts/make_e2e_invoice.py", pdf,
    "--po", "PO-2026-001", "--seller-tax-code", "0101234567", "--seller-name", "CÔNG TY TNHH VĂN PHÒNG PHẨM MINH AN",
    "--line", "Giay A4 Double A 70 gsm|20|85000", "--line", "Giấy Double A A4-80gsm|8|97000",
    "--line", "Hộp mực HP 107A|4|1320000"], { cwd: repo });
  await page.goto(`${WEB}/invoices`);
  await page.getByLabel("File hóa đơn").setInputFiles(pdf);
  await page.getByRole("button", { name: "Tải lên" }).click();
  await page.getByText("Đã nhận hóa đơn").waitFor();
}
await page.waitForTimeout(8000); // background OCR + extraction

await login("giang.hm@deptpilot.example.com"); // accountant
await shot(`${WEB}/invoices`, "web-invoices.png");
const first = page.locator('a[href^="/invoices/"]').first();
if (await first.count()) {
  await first.click();
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(2000);
  await page.screenshot({ path: path.join(OUT, "web-invoice-review.png") });
  console.log("wrote web-invoice-review.png");
}
const matched = page.getByTestId("invoice-match");
if (await matched.count()) {
  await matched.scrollIntoViewIfNeeded();
  await matched.locator("xpath=ancestor::section").screenshot({ path: path.join(OUT, "web-matching.png") });
  console.log("wrote web-matching.png");
}
await login("minh.nd@deptpilot.example.com"); // marketing manager
await shot(`${WEB}/drafts`, "web-drafts.png");

await login("admin@deptpilot.example.com");
await shot(`${WEB}/audit`, "web-audit.png");
await shot(`${WEB}/admin`, "web-admin.png");

// Grafana
await page.context().clearCookies();
await page.goto(`${GRAFANA}/login`);
await page.locator('input[name="user"]').fill("admin");
await page.locator('input[name="password"]').fill(process.env.GRAFANA_ADMIN_PASSWORD ?? "");
await page.getByRole("button", { name: /log in/i }).click();
await page.waitForURL((u) => !u.pathname.startsWith("/login"));
for (const [uid, file] of [
  ["dp-api", "grafana-api.png"],
  ["dp-llm", "grafana-llm.png"],
  ["dp-agent", "grafana-agent.png"],
  ["dp-business", "grafana-business.png"],
]) {
  await shot(`${GRAFANA}/d/${uid}?orgId=1&from=now-6h&to=now&kiosk`, file, 4000);
}
await browser.close();
