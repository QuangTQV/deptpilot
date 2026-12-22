"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Pager } from "@/components/pager";
import { can, useMe } from "@/components/shell";
import { Alert, Badge, Button, Card, Empty, PageTitle, Select, Table } from "@/components/ui";
import { api, errorText, post } from "@/lib/api";
import type { Leave, Page } from "@/lib/types";

export default function LeavesPage() {
  const me = useMe();
  const qc = useQueryClient();
  const reviewer = can(me, "leave:approve");
  const [status, setStatus] = useState(reviewer ? "submitted" : "");
  const [cursor, setCursor] = useState<string[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const before = cursor.at(-1);
  const list = useQuery({
    queryKey: ["leaves", status, before],
    queryFn: () => api<Page<Leave>>(`/hr/leaves?limit=20${status ? `&status=${status}` : ""}${before ? `&before=${before}` : ""}`),
  });
  const decide = useMutation({
    mutationFn: ({ id, ok }: { id: string; ok: boolean }) => post(`/hr/leaves/${id}/${ok ? "approve" : "reject"}`),
    onSuccess: () => { setMsg(null); qc.invalidateQueries({ queryKey: ["leaves"] }); },
    onError: (e) => setMsg(errorText(e)),
  });

  return (
    <>
      <PageTitle sub={reviewer ? "Đơn của toàn công ty (bạn có quyền duyệt)." : "Đơn nghỉ của bạn. Xin nghỉ qua mục Trò chuyện hoặc Telegram."}>
        Nghỉ phép
      </PageTitle>
      {msg && <div className="mb-3"><Alert>{msg}</Alert></div>}
      <Card title="Đơn nghỉ" actions={
        <Select aria-label="Trạng thái" value={status} onChange={(e) => { setStatus(e.target.value); setCursor([]); }}>
          <option value="">Tất cả</option>
          {["submitted", "approved", "rejected", "cancelled"].map((s) => <option key={s}>{s}</option>)}
        </Select>
      }>
        {list.error && <Alert>{errorText(list.error)}</Alert>}
        {list.data?.items.length === 0 && <Empty>Không có đơn nào.</Empty>}
        {!!list.data?.items.length && (
          <Table head={["Nhân viên", "Từ", "Đến", "Số ngày", "Lý do", "Trạng thái", ""]}>
            {list.data.items.map((l) => (
              <tr key={l.id}>
                <td className="px-2 py-2">{l.employee}</td>
                <td className="px-2 py-2">{l.start_date}</td>
                <td className="px-2 py-2">{l.end_date}</td>
                <td className="px-2 py-2">{l.days}</td>
                <td className="px-2 py-2 text-slate-600">{l.reason ?? "—"}</td>
                <td className="px-2 py-2"><Badge>{l.status}</Badge></td>
                <td className="px-2 py-2 text-right">
                  {reviewer && l.status === "submitted" && (
                    <div className="flex justify-end gap-1">
                      <Button onClick={() => decide.mutate({ id: l.id, ok: true })}>Duyệt</Button>
                      <Button variant="outline" onClick={() => decide.mutate({ id: l.id, ok: false })}>Từ chối</Button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </Table>
        )}
        <Pager cursor={cursor} next={list.data?.next_cursor ?? null} setCursor={setCursor} />
      </Card>
    </>
  );
}
