"use client";

import { useState } from "react";
import { Alert, Button, Card, Input, PageTitle, Table } from "@/components/ui";
import { errorText, post, upload } from "@/lib/api";

type Totals = Record<string, string | number | null>;
type Report = {
  period: { from: string; to: string };
  totals: Totals;
  previous: Totals | null;
  change: Record<string, string | number | null>;
  campaigns: (Totals & { campaign: string })[];
  top: string[];
  bottom: string[];
};
type Analysis = { report: Report; narrative: string; narrative_source: "model" | "template" };

const METRICS: [string, string][] = [
  ["impressions", "Hiển thị"], ["clicks", "Nhấp"], ["cost", "Chi phí"], ["conversions", "Chuyển đổi"],
  ["revenue", "Doanh thu"], ["ctr", "CTR"], ["cpc", "CPC"], ["cpa", "CPA"], ["roas", "ROAS"],
];

const MONEY = new Set(["cost", "revenue", "cpc", "cpa"]);
const nf0 = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat("vi-VN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// Display only: the report keeps exact decimal strings; this rounds for reading.
function fmt(key: string, v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  if (MONEY.has(key)) return `${nf0.format(n)} ₫`;
  if (key === "ctr") return `${nf2.format(n * 100)} %`;
  if (key === "roas") return nf2.format(n);
  return nf0.format(n);
}

function Change({ v }: { v: string | number | null | undefined }) {
  if (v === null || v === undefined || v === "") return <span className="text-slate-400">—</span>;
  const n = Number(v) * 100;
  const cls = n > 0 ? "text-emerald-700" : n < 0 ? "text-red-700" : "text-slate-600";
  return <span className={cls}>{n > 0 ? "+" : ""}{nf2.format(n)} %</span>;
}

function Bars({ rows }: { rows: { label: string; value: number }[] }) {
  const max = Math.max(...rows.map((r) => r.value), 1e-9);
  return (
    <div className="space-y-1" role="img" aria-label="ROAS theo chiến dịch">
      {rows.map((r) => (
        <div key={r.label} className="flex items-center gap-2 text-xs">
          <span className="w-32 truncate">{r.label}</span>
          <div className="h-3 flex-1 rounded bg-slate-100"><div className="h-3 rounded bg-sky-600" style={{ width: `${(r.value / max) * 100}%` }} /></div>
          <span className="w-12 text-right tabular-nums">{nf2.format(r.value)}</span>
        </div>
      ))}
    </div>
  );
}

export default function CampaignsPage() {
  const [data, setData] = useState<Analysis | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onUpload(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const up = await upload<{ upload_id: string; rows: number }>("/marketing/campaigns", new FormData(e.currentTarget));
      setData(await post<Analysis>(`/marketing/campaigns/${up.upload_id}/analyze`));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const r = data?.report;
  return (
    <>
      <PageTitle sub="CSV cột: campaign, channel, date, impressions, clicks, cost, conversions, revenue (tối đa 5 000 dòng).">Phân tích chiến dịch</PageTitle>
      <Card title="Tải CSV" className="mb-4">
        <form onSubmit={onUpload} className="flex flex-wrap items-center gap-2">
          <Input name="file" type="file" accept=".csv" required className="max-w-sm" aria-label="File CSV" />
          <Button type="submit" disabled={busy}>{busy ? "Đang phân tích…" : "Phân tích"}</Button>
        </form>
        {error && <div className="mt-3"><Alert>{error}</Alert></div>}
      </Card>
      {r && data && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title={`Kỳ ${r.period.from} – ${r.period.to}`}>
            <Table head={["Chỉ số", "Kỳ này", "Kỳ trước", "Thay đổi"]}>
              {METRICS.map(([k, label]) => (
                <tr key={k}>
                  <td className="px-2 py-1">{label}</td>
                  <td className="px-2 py-1 tabular-nums">{fmt(k, r.totals[k])}</td>
                  <td className="px-2 py-1 tabular-nums">{fmt(k, r.previous?.[k])}</td>
                  <td className="px-2 py-1 tabular-nums"><Change v={r.change[k]} /></td>
                </tr>
              ))}
            </Table>
          </Card>
          <div className="space-y-4">
            <Card title="Nhận xét">
              <p className="text-sm">{data.narrative}</p>
              <p className="mt-2 text-xs text-slate-500">
                {data.narrative_source === "model" ? "Do model viết; mọi con số đã được đối chiếu với báo cáo." : "Bản tóm tắt tự động (nhận xét của model có số không có trong báo cáo nên bị bỏ)."}
              </p>
            </Card>
            <Card title="ROAS theo chiến dịch">
              <Bars rows={r.campaigns.map((c) => ({ label: c.campaign, value: Number(c.roas ?? 0) }))} />
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
