"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Alert, Badge, Button, Card, Empty, PageTitle, Select, Table, fmtDate } from "@/components/ui";
import { api, errorText, post } from "@/lib/api";
import type { Approval } from "@/lib/types";

type Decision = { status: string; message: string; download?: string };

export default function ApprovalsPage() {
  const qc = useQueryClient();
  const [status, setStatus] = useState("pending");
  const [note, setNote] = useState<{ kind: "ok" | "error"; text: string; download?: string } | null>(null);
  const list = useQuery({
    queryKey: ["approvals", status],
    queryFn: () => api<Approval[]>(`/approvals?status=${status}`),
    refetchInterval: 10_000,
  });
  const decide = useMutation({
    mutationFn: ({ id, ok }: { id: string; ok: boolean }) =>
      post<Decision>(`/approvals/${id}/${ok ? "approve" : "reject"}`),
    onSuccess: (r) => {
      setNote({ kind: r.status === "failed" ? "error" : "ok", text: r.message, download: r.download });
      qc.invalidateQueries();
    },
    onError: (e) => setNote({ kind: "error", text: errorText(e) }),
  });

  return (
    <>
      <PageTitle sub="Mỗi thao tác có tác dụng phụ chỉ chạy sau khi đúng người xác nhận. Mã hash cho biết nội dung đã duyệt không bị đổi.">
        Hộp duyệt
      </PageTitle>
      {note && (
        <div className="mb-3">
          <Alert kind={note.kind}>
            {note.text}{" "}
            {note.download && (
              <a className="underline" href={`/api/accounting/exports/${note.download}`}>Tải file</a>
            )}
          </Alert>
        </div>
      )}
      <Card title="Yêu cầu" actions={
        <Select aria-label="Trạng thái" value={status} onChange={(e) => setStatus(e.target.value)}>
          {["pending", "executed", "rejected", "expired", "failed"].map((s) => <option key={s}>{s}</option>)}
        </Select>
      }>
        {list.error && <Alert>{errorText(list.error)}</Alert>}
        {list.data?.length === 0 && <Empty>Không có yêu cầu nào.</Empty>}
        {!!list.data?.length && (
          <Table head={["Nội dung", "Công cụ", "Hash", "Hết hạn", "Trạng thái", ""]}>
            {list.data.map((a) => (
              <tr key={a.id} data-testid="approval-row">
                <td className="px-2 py-2">{a.summary}{a.mine && <span className="ml-1 text-xs text-slate-500">(của bạn)</span>}</td>
                <td className="px-2 py-2 font-mono text-xs">{a.tool_name}</td>
                <td className="px-2 py-2 font-mono text-xs">{a.hash_prefix}</td>
                <td className="px-2 py-2 text-xs">{fmtDate(a.expires_at)}</td>
                <td className="px-2 py-2"><Badge>{a.status}</Badge></td>
                <td className="px-2 py-2 text-right">
                  {a.status === "pending" && (
                    <div className="flex justify-end gap-1">
                      <Button disabled={decide.isPending} onClick={() => decide.mutate({ id: a.id, ok: true })}>Xác nhận</Button>
                      <Button variant="outline" disabled={decide.isPending} onClick={() => decide.mutate({ id: a.id, ok: false })}>Từ chối</Button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}
