"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Pager } from "@/components/pager";
import { Alert, Badge, Card, Empty, Input, PageTitle, Table, fmtDate } from "@/components/ui";
import { api, errorText } from "@/lib/api";
import type { AuditRow } from "@/lib/types";

type Verify = { ok: boolean; checked: number; first_break_id?: number | null; [k: string]: unknown };

export default function AuditPage() {
  const [action, setAction] = useState("");
  const [cursor, setCursor] = useState<string[]>([]);
  const before = cursor.at(-1);
  const rows = useQuery({
    queryKey: ["audit", action, before],
    queryFn: () => api<{ items: AuditRow[]; next_cursor: number | null }>(`/audit?limit=50${action ? `&action=${encodeURIComponent(action)}` : ""}${before ? `&before=${before}` : ""}`),
  });
  const verify = useQuery({ queryKey: ["audit-verify"], queryFn: () => api<Verify>("/audit/verify") });

  return (
    <>
      <PageTitle sub="Chỉ ghi thêm, không sửa/xóa được; mỗi dòng nối hash với dòng trước.">Nhật ký audit</PageTitle>
      <div className="mb-3">
        {verify.data && (verify.data.ok
          ? <Alert kind="ok">Chuỗi hash nguyên vẹn ({String(verify.data.checked ?? "")} dòng đã kiểm).</Alert>
          : <Alert>Chuỗi hash bị phá vỡ tại dòng {String(verify.data.first_break_id ?? "?")}.</Alert>)}
        {verify.error && <Alert>{errorText(verify.error)}</Alert>}
      </div>
      <Card title="Sự kiện" actions={<Input aria-label="Lọc theo action" placeholder="action, vd. tool.execute" value={action}
        onChange={(e) => { setAction(e.target.value); setCursor([]); }} className="w-56" />}>
        {rows.error && <Alert>{errorText(rows.error)}</Alert>}
        {rows.data?.items.length === 0 && <Empty>Không có sự kiện.</Empty>}
        {!!rows.data?.items.length && (
          <Table head={["#", "Thời gian", "Action", "Đối tượng", "Quyết định", "Request"]}>
            {rows.data.items.map((a) => (
              <tr key={a.id}>
                <td className="px-2 py-1 text-xs">{a.id}</td>
                <td className="px-2 py-1 text-xs">{fmtDate(a.ts)}</td>
                <td className="px-2 py-1 font-mono text-xs">{a.action}</td>
                <td className="px-2 py-1 text-xs">{a.resource_type}{a.resource_id ? ` · ${a.resource_id.slice(0, 8)}` : ""}</td>
                <td className="px-2 py-1"><Badge>{a.decision}</Badge></td>
                <td className="px-2 py-1 font-mono text-xs">{a.request_id?.slice(0, 12) ?? "—"}</td>
              </tr>
            ))}
          </Table>
        )}
        <Pager cursor={cursor} next={rows.data?.next_cursor != null ? String(rows.data.next_cursor) : null} setCursor={setCursor} />
      </Card>
    </>
  );
}
