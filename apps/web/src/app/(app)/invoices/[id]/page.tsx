"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { can, useMe } from "@/components/shell";
import { Alert, Badge, Button, Card, Field, Input, PageTitle } from "@/components/ui";
import { api, errorText, patch, post } from "@/lib/api";
import { MatchCard, OVERRIDABLE } from "./match";
import type { InvoiceDetail, ToolResult } from "@/lib/types";

const FIELDS: [string, string][] = [
  ["invoice_no", "Số hóa đơn"], ["invoice_series", "Ký hiệu"], ["issue_date", "Ngày lập"],
  ["po_no", "Đơn đặt hàng"], ["seller_name", "Bên bán"], ["seller_tax_code", "MST bên bán"], ["buyer_name", "Bên mua"],
  ["buyer_tax_code", "MST bên mua"], ["currency", "Tiền tệ"], ["subtotal", "Tiền hàng"],
  ["vat_amount", "Tiền thuế"], ["total_amount", "Tổng thanh toán"],
];

const FLAG_TEXT: Record<string, string> = {
  MISSING_REQUIRED_FIELD: "Thiếu trường bắt buộc", LINE_SUM_MISMATCH: "Tổng dòng không khớp tiền hàng",
  TOTAL_MISMATCH: "Tiền hàng + thuế ≠ tổng", VAT_RATE_INVALID: "Thuế suất không hợp lệ",
  TAX_CODE_FORMAT: "Mã số thuế sai định dạng", DATE_IN_FUTURE: "Ngày ở tương lai",
  DATE_TOO_OLD: "Hóa đơn quá cũ (có thể chấp nhận)", DUPLICATE_INVOICE: "Trùng hóa đơn đã có",
  PO_NOT_FOUND: "Không có đơn đặt hàng này trong hệ thống", PO_VENDOR_MISMATCH: "Bên bán khác với đơn đặt hàng",
  PO_CURRENCY_MISMATCH: "Tiền tệ khác với đơn đặt hàng", PO_ITEM_UNMATCHED: "Có mặt hàng không nằm trong đơn",
  PO_ITEM_AMBIGUOUS: "Mặt hàng giống nhiều dòng trong đơn, cần chọn", PO_LINE_INCOMPLETE: "Thiếu số lượng hoặc đơn giá để đối chiếu",
  PO_PRICE_OVER: "Đơn giá cao hơn đơn đặt hàng", PO_QTY_OVER_RECEIVED: "Tính tiền nhiều hơn số đã nhận",
  PO_VAT_MISMATCH: "Thuế suất khác với đơn đặt hàng",
  OVER_LIMIT: "Vượt hạn mức (có thể chấp nhận)", LOW_CONFIDENCE: "Độ tin cậy thấp (có thể chấp nhận)",
};

export default function InvoiceDetailPage() {
  const { id } = useParams<{ id: string }>();
  const me = useMe();
  const qc = useQueryClient();
  const reviewer = can(me, "invoice:review");
  const [form, setForm] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "error" | "info"; text: string } | null>(null);
  const inv = useQuery({
    queryKey: ["invoice", id],
    queryFn: () => api<InvoiceDetail>(`/accounting/invoices/${id}`),
    refetchInterval: (q) => (["uploaded", "processing"].includes(q.state.data?.status ?? "") ? 2000 : false),
  });
  // Reload the form when the stored fields change (after a save or a new comparison), during
  // render rather than in an effect: https://react.dev/learn/you-might-not-need-an-effect
  const [formFor, setFormFor] = useState<string | null>(null);
  const ex = inv.data?.extracted;
  if (ex && inv.data && inv.data.fields_hash !== formFor) {
    setFormFor(inv.data.fields_hash);
    setForm(Object.fromEntries(FIELDS.map(([k]) => [k, (ex[k] as string | null) ?? ""])));
  }

  const save = useMutation({
    mutationFn: () => {
      const ex = inv.data?.extracted ?? {};
      const fields = Object.fromEntries(Object.entries(form).filter(([k, v]) => (ex[k] ?? "") !== v));
      return patch<{ flags: string[] }>(`/accounting/invoices/${id}`, { fields });
    },
    onSuccess: (r) => {
      setMsg({ kind: "ok", text: r.flags.length ? `Đã lưu. Còn ${r.flags.length} cảnh báo.` : "Đã lưu, không còn cảnh báo." });
      qc.invalidateQueries({ queryKey: ["invoice", id] });
    },
    onError: (e) => setMsg({ kind: "error", text: errorText(e) }),
  });
  const exceptions = can(me, "match:override")
    ? (inv.data?.flags ?? []).filter((f) => OVERRIDABLE.includes(f)) : [];
  const decide = useMutation({
    mutationFn: (ok: boolean) =>
      post<ToolResult>(`/accounting/invoices/${id}/${ok ? "approve" : "reject"}`, {
        fields_hash: inv.data!.fields_hash, reason, override: ok && exceptions.length > 0,
      }),
    onSuccess: (r) => setMsg({ kind: "info", text: `${r.summary ?? "Đã tạo yêu cầu"} — xác nhận trong Hộp duyệt.` }),
    onError: (e) => setMsg({ kind: "error", text: errorText(e) }),
  });

  if (inv.error) return <Alert>{errorText(inv.error)}</Alert>;
  if (!inv.data) return <p className="text-sm text-slate-500">Đang tải…</p>;
  const d = inv.data;
  const dirty = Object.entries(form).some(([k, v]) => ((d.extracted?.[k] as string | null) ?? "") !== v);
  const editable = reviewer && ["needs_review", "validated"].includes(d.status);
  const isPdf = d.file_name.toLowerCase().endsWith(".pdf");

  return (
    <>
      <PageTitle sub={<Link className="underline" href="/invoices">← Danh sách</Link>}>
        {d.file_name} <Badge>{d.status}</Badge>
      </PageTitle>
      {msg && <div className="mb-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Bản gốc">
          {isPdf ? (
            <iframe title="Hóa đơn" src={`/api/accounting/invoices/${id}/file`} className="h-[70vh] w-full rounded border" />
          ) : (
            // eslint-disable-next-line @next/next/no-img-element
            <img alt="Hóa đơn" src={`/api/accounting/invoices/${id}/file`} className="w-full rounded border" />
          )}
        </Card>
        <div className="space-y-4">
          {d.flags.length > 0 && (
            <Card title="Cảnh báo">
              <ul className="space-y-1 text-sm" data-testid="invoice-flags">
                {d.flags.map((f) => <li key={f}><Badge tone="amber">{f}</Badge> {FLAG_TEXT[f.split(":")[0]] ?? ""}</li>)}
              </ul>
            </Card>
          )}
          {d.error && <Alert>Không đọc được hóa đơn ({d.error}).</Alert>}
          <Card title="Dữ liệu trích xuất" actions={editable && (
            <Button variant="outline" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>Lưu sửa đổi</Button>
          )}>
            <div className="grid gap-3 sm:grid-cols-2">
              {FIELDS.map(([k, label]) => {
                const conf = d.confidence?.[k];
                const low = conf !== undefined && conf < 0.8;
                return (
                  <Field key={k} label={`${label}${conf !== undefined ? ` · ${Math.round(conf * 100)}%` : ""}`}>
                    <Input value={form[k] ?? ""} disabled={!editable} aria-invalid={low}
                      className={low ? "border-amber-400 bg-amber-50" : ""}
                      onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
                  </Field>
                );
              })}
            </div>
            {!!d.extracted?.lines?.length && (
              <table className="mt-4 w-full text-xs">
                <thead className="text-slate-500"><tr><th className="text-left">Mô tả</th><th>SL</th><th>Đơn giá</th><th>Thành tiền</th><th>VAT</th></tr></thead>
                <tbody>
                  {d.extracted.lines.map((l, i) => (
                    <tr key={i} className="border-t">
                      <td>{l.description}</td><td className="text-right">{l.quantity}</td>
                      <td className="text-right">{l.unit_price}</td><td className="text-right">{l.amount}</td>
                      <td className="text-right">{l.vat_rate}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
          <MatchCard inv={d} editable={editable} describe={(f) => FLAG_TEXT[f] ?? f}
            onDone={(text) => { setMsg({ kind: "ok", text }); qc.invalidateQueries({ queryKey: ["invoice", id] }); }}
            onError={(e) => setMsg({ kind: "error", text: errorText(e) })} />
          {editable && (
            <Card title="Quyết định">
              <p className="mb-2 text-xs text-slate-500">Duyệt gắn với mã nội dung <span className="font-mono">{d.fields_hash.slice(0, 12)}</span>; sửa sau đó sẽ làm yêu cầu cũ mất hiệu lực.</p>
              {exceptions.length > 0 && (
                <div className="mb-3">
                  <Field label="Lý do chấp nhận chênh lệch với đơn hàng">
                    <Input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
                  </Field>
                </div>
              )}
              <div className="flex gap-2">
                <Button disabled={dirty || decide.isPending || (exceptions.length > 0 && reason.trim().length < 10)}
                  onClick={() => decide.mutate(true)}>{exceptions.length > 0 ? "Duyệt ngoại lệ" : "Duyệt"}</Button>
                <Button variant="danger" disabled={dirty || decide.isPending} onClick={() => decide.mutate(false)}>Từ chối</Button>
              </div>
              {dirty && <p className="mt-2 text-xs text-amber-700">Lưu sửa đổi trước khi quyết định.</p>}
            </Card>
          )}
        </div>
      </div>
    </>
  );
}
