"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Pager } from "@/components/pager";
import { can, useMe } from "@/components/shell";
import { Alert, Badge, Button, Card, Empty, Field, Input, PageTitle, Select, Table, Textarea, fmtDate } from "@/components/ui";
import { api, errorText, post } from "@/lib/api";
import type { Draft, Page } from "@/lib/types";

export default function DraftsPage() {
  const me = useMe();
  const router = useRouter();
  const [status, setStatus] = useState("");
  const [cursor, setCursor] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const before = cursor.at(-1);
  const list = useQuery({
    queryKey: ["drafts", status, before],
    queryFn: () => api<Page<Draft>>(`/marketing/drafts?limit=20${status ? `&status=${status}` : ""}${before ? `&before=${before}` : ""}`),
  });
  const create = useMutation({
    mutationFn: (body: { channel: string; title: string; body: string }) => post<Draft>("/marketing/drafts", body),
    onSuccess: (d) => router.push(`/drafts/${d.id}`),
    onError: (e) => setError(errorText(e)),
  });

  function onCreate(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    create.mutate({ channel: String(f.get("channel")), title: String(f.get("title")), body: String(f.get("body")) });
  }

  return (
    <>
      <PageTitle sub="Viết → kiểm tra luật thương hiệu → nộp → quản lý duyệt → hẹn giờ đăng.">Bài nháp</PageTitle>
      {error && <div className="mb-3"><Alert>{error}</Alert></div>}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Danh sách" className="lg:col-span-2" actions={
          <Select aria-label="Trạng thái" value={status} onChange={(e) => { setStatus(e.target.value); setCursor([]); }}>
            <option value="">Tất cả</option>
            {["draft", "submitted", "approved", "scheduled", "published", "rejected"].map((s) => <option key={s}>{s}</option>)}
          </Select>
        }>
          {list.error && <Alert>{errorText(list.error)}</Alert>}
          {list.data?.items.length === 0 && <Empty>Chưa có bài nháp.</Empty>}
          {!!list.data?.items.length && (
            <Table head={["Tiêu đề", "Kênh", "Lỗi", "Hẹn đăng", "Trạng thái"]}>
              {list.data.items.map((d) => (
                <tr key={d.id}>
                  <td className="px-2 py-2"><Link className="text-sky-700 underline" href={`/drafts/${d.id}`}>{d.title}</Link></td>
                  <td className="px-2 py-2">{d.channel}</td>
                  <td className="px-2 py-2">{d.violations.length ? <Badge tone="red">{d.violations.length}</Badge> : <Badge tone="green">0</Badge>}</td>
                  <td className="px-2 py-2 text-xs">{fmtDate(d.scheduled_at)}</td>
                  <td className="px-2 py-2"><Badge>{d.status}</Badge></td>
                </tr>
              ))}
            </Table>
          )}
          <Pager cursor={cursor} next={list.data?.next_cursor ?? null} setCursor={setCursor} />
        </Card>
        {can(me, "draft:create") && (
          <Card title="Bài mới">
            <form onSubmit={onCreate} className="space-y-3">
              <Field label="Kênh">
                <Select name="channel" defaultValue="facebook" className="w-full">
                  <option>facebook</option><option>linkedin</option><option>email</option>
                </Select>
              </Field>
              <Field label="Tiêu đề"><Input name="title" required maxLength={200} /></Field>
              <Field label="Nội dung"><Textarea name="body" required rows={6} maxLength={10000} /></Field>
              <Button type="submit" disabled={create.isPending}>Tạo và kiểm tra</Button>
            </form>
          </Card>
        )}
      </div>
    </>
  );
}
