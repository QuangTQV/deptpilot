"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Badge, Card, Select } from "@/components/ui";
import { api, post, put } from "@/lib/api";
import type { InvoiceDetail, OrderDetail, OrderSummary, Page } from "@/lib/types";

// Differences a manager may accept with a reason; mirrors matching.OVERRIDABLE in the API.
export const OVERRIDABLE = ["PO_ITEM_UNMATCHED", "PO_PRICE_OVER", "PO_QTY_OVER_RECEIVED", "PO_VAT_MISMATCH"];

const num = (v: string | null | undefined) => (v == null ? "—" : Number(v).toLocaleString("vi-VN"));

/** Three-way match: each invoice line beside the order and what was received. */
export function MatchCard({ inv, editable, describe, onDone, onError }: {
  inv: InvoiceDetail; editable: boolean; describe: (flag: string) => string;
  onDone: (text: string) => void; onError: (e: unknown) => void;
}) {
  const match = inv.match;
  const orders = useQuery({
    queryKey: ["orders", "pick"], enabled: editable,
    queryFn: () => api<Page<OrderSummary>>("/accounting/orders?limit=100"),
  });
  const order = useQuery({
    queryKey: ["order", match?.po_id], enabled: editable && !!match,
    queryFn: () => api<OrderDetail>(`/accounting/orders/${match!.po_id}`),
  });
  const link = useMutation({
    mutationFn: (po_id: string | null) => put(`/accounting/invoices/${inv.id}/order`, { po_id }),
    onSuccess: () => onDone("Đã đối chiếu lại với đơn đặt hàng."), onError,
  });
  const confirm = useMutation({
    mutationFn: (v: { line: number; po_line_id: string }) => post(`/accounting/invoices/${inv.id}/items`, v),
    onSuccess: () => onDone("Đã ghi nhớ tên hàng này cho nhà cung cấp."), onError,
  });
  if (!match && !editable) return null;

  return (
    <Card title="Đối soát đơn hàng – nhận hàng – hóa đơn" actions={editable && (
      <Select aria-label="Chọn đơn đặt hàng" value={match?.po_id ?? ""} disabled={link.isPending}
        onChange={(e) => link.mutate(e.target.value || null)}>
        <option value="">Theo số đơn trên hóa đơn</option>
        {orders.data?.items.map((o) => <option key={o.id} value={o.id}>{o.po_no} · {o.vendor_name}</option>)}
      </Select>
    )}>
      {!match ? <p className="text-sm text-slate-500">Hóa đơn chưa gắn với đơn đặt hàng nào.</p> : (
        <div data-testid="invoice-match">
          <p className="mb-3 text-sm">
            Đơn <Link className="text-sky-700 underline" href={`/orders/${match.po_id}`}>{match.po_no}</Link>{" · "}
            {Number(match.overcharge) > 0
              ? <strong className="text-red-700">Nguy cơ trả dư {num(match.overcharge)} {inv.currency}</strong>
              : match.flags.length ? "Cần kiểm tra" : <span className="text-emerald-700">Khớp hoàn toàn</span>}
          </p>
          <ul className="space-y-3 text-sm">
            {match.lines.map((m) => {
              const line = inv.extracted?.lines?.[m.line];
              return (
                <li key={m.line} className="rounded border border-slate-200 p-2">
                  <div className="font-medium">{line?.description}</div>
                  <div className="text-xs text-slate-500">
                    {m.po_description
                      ? <>→ {m.po_description} {m.source === "alias" ? "(đã xác nhận)" : `(${Math.round(m.score * 100)}%)`}</>
                      : "→ Không có trong đơn"}
                  </div>
                  {m.po_line_id && (
                    <div className="mt-1 text-xs">
                      Hóa đơn {num(line?.quantity)} × {num(line?.unit_price)}{" · "}Đơn {num(m.ordered)} × {num(m.po_unit_price)}
                      {" · "}Đã nhận {num(m.received)}{" · "}Đã tính trước đó {num(m.billed_before)}
                    </div>
                  )}
                  {m.issues.map((f) => <div key={f} className="mt-1"><Badge tone="amber">{f}</Badge> <span className="text-xs">{describe(f)}</span></div>)}
                  {editable && (m.candidates.length > 0 || !m.po_line_id) && (
                    <Select className="mt-2" aria-label={`Mặt hàng tương ứng với dòng ${m.line + 1}`} value="" disabled={confirm.isPending}
                      onChange={(e) => confirm.mutate({ line: m.line, po_line_id: e.target.value })}>
                      <option value="" disabled>Chọn mặt hàng đúng…</option>
                      {order.data?.lines.map((l) => <option key={l.id} value={l.id}>{l.description}</option>)}
                    </Select>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </Card>
  );
}
