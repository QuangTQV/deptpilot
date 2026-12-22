// Capture README screenshots of the dashboard and the provisioned Grafana dashboards.
// Usage (stack running, seeded):  set -a; . ../../.env; set +a; node scripts/screenshots.mjs
import { mkdirSync } from "node:fs";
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
await login("minh.nd@deptpilot.example.com"); // marketing manager
await shot(`${WEB}/drafts`, "web-drafts.png");

// Chat: a balance question, then a leave request that stops at a confirmation card (left
// unconfirmed; the approval expires on its own after 15 minutes).
await login("an.nv@deptpilot.example.com"); // HR employee
await page.goto(`${WEB}/chat`);
await page.getByLabel("Tin nhắn").fill("Tôi còn mấy ngày phép?");
await page.getByRole("button", { name: "Gửi" }).click();
await page.getByText(/còn lại/).waitFor({ timeout: 30_000 });
const d = new Date();
d.setDate(d.getDate() + 40);
while ([0, 6].includes(d.getDay())) d.setDate(d.getDate() + 1);
const day = `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}/${d.getFullYear()}`;
await page.getByLabel("Tin nhắn").fill(`Cho tôi nghỉ ngày ${day} vì việc gia đình`);
await page.getByRole("button", { name: "Gửi" }).click();
await page.getByTestId("chat-approval").last().waitFor({ timeout: 30_000 });
await page.waitForTimeout(800);
await page.screenshot({ path: path.join(OUT, "web-chat.png") });
console.log("wrote web-chat.png");
await login("admin@deptpilot.example.com");
await shot(`${WEB}/audit`, "web-audit.png");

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
