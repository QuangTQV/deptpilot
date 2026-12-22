"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Alert, Button, Card, Input, PageTitle, Table } from "@/components/ui";
import { api, errorText, post } from "@/lib/api";
import type { OrderDetail } from "@/lib/types";

const num = (v: string) => Number(v).toLocaleString("vi-VN");

export default function OrderPage() {
  const { id } = useParams<{ id: string }>();
  const [qty, setQty] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const order = useQuery({ queryKey: ["order", id], queryFn: () => api<OrderDetail>(`/accounting/orders/${id}`) });
  const entered = Object.entries(qty).filter(([, v]) => Number(v) > 0);
  const receive = useMutation({
    mutationFn: () => post<{ invoices_refreshed: number }>(`/accounting/orders/${id}/receipts`,
      { lines: entered.map(([po_line_id, quantity]) => ({ po_line_id, quantity })) }),
    onSuccess: (r) => { setQty({}); order.refetch(); setMsg({ kind: "ok", text: `Đã ghi nhận hàng về; đối chiếu lại ${r.invoices_refreshed} hóa đơn.` }); },
    onError: (e) => setMsg({ kind: "error", text: errorText(e) }),
  });
  if (order.error) return <Alert>{errorText(order.error)}</Alert>;
  if (!order.data) return <p className="text-sm text-slate-500">Đang tải…</p>;
  const o = order.data;
  return (
    <>
      <PageTitle sub={<><Link className="underline" href="/orders">← Danh sách</Link> · {o.vendor_name} · MST {o.vendor_tax_code}</>}>{o.po_no}</PageTitle>
      {msg && <div className="mb-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      <Card title="Mặt hàng" actions={o.can_receive && (
        <Button disabled={!entered.length || receive.isPending} onClick={() => receive.mutate()}>Xác nhận đã nhận</Button>
      )}>
        <Table head={["Mặt hàng", "Đặt", "Đơn giá", "Đã nhận", "Đã tính tiền", ...(o.can_receive ? ["Nhận thêm"] : [])]}>
          {o.lines.map((l) => (
            <tr key={l.id}>
              <td className="px-2 py-2">{l.description}</td>
              <td className="px-2 py-2">{num(l.quantity)}</td>
              <td className="px-2 py-2">{num(l.unit_price)}</td>
              <td className="px-2 py-2">{num(l.received)}</td>
              <td className="px-2 py-2">{num(l.billed)}</td>
              {o.can_receive && (
                <td className="px-2 py-2">
                  <Input className="w-24" type="number" min="0" step="any" max={Number(l.quantity) - Number(l.received)}
                    aria-label={`Nhận ${l.description}`} value={qty[l.id] ?? ""} onChange={(e) => setQty({ ...qty, [l.id]: e.target.value })} />
                </td>
              )}
            </tr>
          ))}
        </Table>
        {!o.can_receive && <p className="mt-3 text-xs text-slate-500">Phòng đặt hàng xác nhận số lượng nhận; người tạo đơn không tự xác nhận được.</p>}
      </Card>
    </>
  );
}
