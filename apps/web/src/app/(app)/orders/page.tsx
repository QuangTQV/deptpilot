"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Pager } from "@/components/pager";
import { can, useMe } from "@/components/shell";
import { Alert, Button, Card, Empty, Field, fmtDate, Input, PageTitle, Select, Table } from "@/components/ui";
import { api, errorText, post } from "@/lib/api";
import type { OrderSummary, Page } from "@/lib/types";

const EMPTY = { description: "", quantity: "1", unit_price: "", vat_rate: "10" };

export default function OrdersPage() {
  const me = useMe();
  const [cursor, setCursor] = useState<string[]>([]);
  const [lines, setLines] = useState([{ ...EMPTY }]);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const before = cursor.at(-1);
  const list = useQuery({
    queryKey: ["orders", before],
    queryFn: () => api<Page<OrderSummary>>(`/accounting/orders?limit=20${before ? `&before=${before}` : ""}`),
  });
  const create = useMutation({
    mutationFn: (head: Record<string, string>) =>
      post<OrderSummary>("/accounting/orders", { ...head, lines: lines.map((l) => ({ ...l, vat_rate: l.vat_rate || null })) }),
    onSuccess: (o) => { setMsg({ kind: "ok", text: `Đã tạo đơn ${o.po_no}.` }); setLines([{ ...EMPTY }]); list.refetch(); },
    onError: (e) => setMsg({ kind: "error", text: errorText(e) }),
  });
  const setLine = (i: number, key: keyof typeof EMPTY, value: string) =>
    setLines(lines.map((l, n) => (n === i ? { ...l, [key]: value } : l)));

  return (
    <>
      <PageTitle sub="Hóa đơn ghi số đơn sẽ được tự động đối chiếu với đơn và số hàng đã nhận.">Đơn đặt hàng</PageTitle>
      {msg && <div className="mb-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      {can(me, "po:manage") && (
        <Card title="Tạo đơn" className="mb-4">
          <form className="space-y-3" onSubmit={(e) => {
            e.preventDefault();
            create.mutate(Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>);
          }}>
            <div className="grid gap-3 sm:grid-cols-4">
              <Field label="Số đơn"><Input name="po_no" required maxLength={64} placeholder="PO-2026-003" /></Field>
              <Field label="Phòng đặt hàng">
                <Select name="department" className="w-full">
                  {["HR", "MARKETING", "IT"].map((d) => <option key={d}>{d}</option>)}
                </Select>
              </Field>
              <Field label="Nhà cung cấp"><Input name="vendor_name" required maxLength={255} /></Field>
              <Field label="MST nhà cung cấp"><Input name="vendor_tax_code" required pattern="\d{10}(-\d{3})?" /></Field>
            </div>
            {lines.map((l, i) => (
              <div key={i} className="grid grid-cols-12 gap-2">
                <Input className="col-span-6" aria-label={`Mặt hàng ${i + 1}`} placeholder="Mặt hàng" required value={l.description} onChange={(e) => setLine(i, "description", e.target.value)} />
                <Input className="col-span-2" aria-label={`Số lượng ${i + 1}`} type="number" min="0.001" step="any" required value={l.quantity} onChange={(e) => setLine(i, "quantity", e.target.value)} />
                <Input className="col-span-2" aria-label={`Đơn giá ${i + 1}`} type="number" min="0" step="any" placeholder="Đơn giá" required value={l.unit_price} onChange={(e) => setLine(i, "unit_price", e.target.value)} />
                <Input className="col-span-1" aria-label={`VAT ${i + 1}`} type="number" min="0" max="100" value={l.vat_rate} onChange={(e) => setLine(i, "vat_rate", e.target.value)} />
                <Button type="button" variant="ghost" aria-label={`Xóa dòng ${i + 1}`} disabled={lines.length === 1} onClick={() => setLines(lines.filter((_, n) => n !== i))}>✕</Button>
              </div>
            ))}
            <div className="flex gap-2">
              <Button type="button" variant="outline" onClick={() => setLines([...lines, { ...EMPTY }])}>Thêm dòng</Button>
              <Button type="submit" disabled={create.isPending}>Tạo đơn</Button>
            </div>
          </form>
        </Card>
      )}
      <Card title="Danh sách">
        {list.error && <Alert>{errorText(list.error)}</Alert>}
        {list.data?.items.length === 0 && <Empty>Chưa có đơn đặt hàng.</Empty>}
        {!!list.data?.items.length && (
          <Table head={["Số đơn", "Nhà cung cấp", "MST", "Ngày tạo"]}>
            {list.data.items.map((o) => (
              <tr key={o.id}>
                <td className="px-2 py-2"><Link className="text-sky-700 underline" href={`/orders/${o.id}`}>{o.po_no}</Link></td>
                <td className="px-2 py-2">{o.vendor_name}</td>
                <td className="px-2 py-2">{o.vendor_tax_code}</td>
                <td className="px-2 py-2">{fmtDate(o.created_at)}</td>
              </tr>
            ))}
          </Table>
        )}
        <Pager cursor={cursor} next={list.data?.next_cursor ?? null} setCursor={setCursor} />
      </Card>
    </>
  );
}
