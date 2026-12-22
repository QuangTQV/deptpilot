"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Pager } from "@/components/pager";
import { can, useMe } from "@/components/shell";
import { Alert, Badge, Button, Card, Empty, Input, PageTitle, Select, Table } from "@/components/ui";
import { api, errorText, post, upload } from "@/lib/api";
import type { InvoiceSummary, Page, ToolResult } from "@/lib/types";

export default function InvoicesPage() {
  const me = useMe();
  const reviewer = can(me, "invoice:review");
  const [status, setStatus] = useState("");
  const [cursor, setCursor] = useState<string[]>([]);
  const [msg, setMsg] = useState<{ kind: "ok" | "error" | "info"; text: string } | null>(null);
  const before = cursor.at(-1);
  const list = useQuery({
    queryKey: ["invoices", status, before],
    queryFn: () => api<Page<InvoiceSummary>>(`/accounting/invoices?limit=20${status ? `&status=${status}` : ""}${before ? `&before=${before}` : ""}`),
    refetchInterval: (q) => (q.state.data?.items.some((i) => ["uploaded", "processing"].includes(i.status)) ? 2000 : false),
  });
  const exp = useMutation({
    mutationFn: (format: "csv" | "xlsx") => post<ToolResult>("/accounting/exports", { format }),
    onSuccess: (r) => setMsg({ kind: "info", text: `${r.summary ?? "Yêu cầu xuất"} — xác nhận trong Hộp duyệt để tải file.` }),
    onError: (e) => setMsg({ kind: "error", text: errorText(e) }),
  });

  async function onUpload(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const el = e.currentTarget;
    const form = new FormData(el);
    try {
      await upload("/accounting/invoices", form);
      setMsg({ kind: "ok", text: "Đã nhận hóa đơn, đang đọc…" });
      el.reset();
      list.refetch();
    } catch (err) {
      setMsg({ kind: "error", text: errorText(err) });
    }
  }

  return (
    <>
      <PageTitle sub={reviewer ? "Tất cả hóa đơn công ty." : "Hóa đơn bạn đã gửi."}>Hóa đơn</PageTitle>
      {msg && <div className="mb-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      <Card title="Gửi hóa đơn" className="mb-4">
        <form onSubmit={onUpload} className="flex flex-wrap items-center gap-2">
          <Input name="file" type="file" required accept=".pdf,.png,.jpg,.jpeg,.webp" className="max-w-sm" aria-label="File hóa đơn" />
          <Button type="submit">Tải lên</Button>
          <span className="text-xs text-slate-500">PDF hoặc ảnh, tối đa 10 MB.</span>
        </form>
      </Card>
      <Card title="Danh sách" actions={<>
        <Select aria-label="Trạng thái" value={status} onChange={(e) => { setStatus(e.target.value); setCursor([]); }}>
          <option value="">Tất cả</option>
          {["uploaded", "processing", "needs_review", "validated", "approved", "rejected", "exported", "failed"].map((s) => <option key={s}>{s}</option>)}
        </Select>
        {can(me, "invoice:export") && <>
          <Button variant="outline" onClick={() => exp.mutate("csv")}>Xuất CSV</Button>
          <Button variant="outline" onClick={() => exp.mutate("xlsx")}>Xuất XLSX</Button>
        </>}
      </>}>
        {list.error && <Alert>{errorText(list.error)}</Alert>}
        {list.data?.items.length === 0 && <Empty>Chưa có hóa đơn.</Empty>}
        {!!list.data?.items.length && (
          <Table head={["File", "Số HĐ", "Ngày", "Tổng tiền", "Cảnh báo", "Trạng thái"]}>
            {list.data.items.map((i) => (
              <tr key={i.id}>
                <td className="px-2 py-2"><Link className="text-sky-700 underline" href={`/invoices/${i.id}`}>{i.file_name}</Link></td>
                <td className="px-2 py-2">{i.invoice_no ?? "—"}</td>
                <td className="px-2 py-2">{i.issue_date ?? "—"}</td>
                <td className="px-2 py-2">{i.total_amount ? `${Number(i.total_amount).toLocaleString("vi-VN")} ${i.currency ?? ""}` : "—"}</td>
                <td className="px-2 py-2">{i.flags.length ? <Badge tone="amber">{i.flags.length}</Badge> : "—"}</td>
                <td className="px-2 py-2"><Badge>{i.status}</Badge></td>
              </tr>
            ))}
          </Table>
        )}
        <Pager cursor={cursor} next={list.data?.next_cursor ?? null} setCursor={setCursor} />
      </Card>
    </>
  );
}
