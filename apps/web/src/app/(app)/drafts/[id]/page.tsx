"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Fragment, useState } from "react";
import { can, useMe } from "@/components/shell";
import { Alert, Badge, Button, Card, Field, Input, PageTitle, Textarea, fmtDate } from "@/components/ui";
import { api, errorText, patch, post } from "@/lib/api";
import type { Draft, ToolResult, Violation } from "@/lib/types";

// Body with each rule violation highlighted at its exact character span. The API counts
// Unicode code points (Python), while JS strings index UTF-16 units, so emojis would shift
// every later span: slice an array of code points instead.
function Highlighted({ body: text, violations }: { body: string; violations: Violation[] }) {
  const chars = Array.from(text);
  const body = { slice: (a: number, b?: number) => chars.slice(a, b).join("") };
  const spans = [...violations].filter((v) => v.end > v.start).sort((a, b) => a.start - b.start);
  const parts: React.ReactNode[] = [];
  let at = 0;
  spans.forEach((v, i) => {
    if (v.start < at) return;
    parts.push(<Fragment key={`t${i}`}>{body.slice(at, v.start)}</Fragment>);
    parts.push(<mark key={`m${i}`} title={v.message} className="rounded bg-red-200 px-0.5">{body.slice(v.start, v.end)}</mark>);
    at = v.end;
  });
  parts.push(<Fragment key="end">{body.slice(at)}</Fragment>);
  return <div className="whitespace-pre-wrap rounded border bg-slate-50 p-3 text-sm" data-testid="draft-preview">{parts}</div>;
}

export default function DraftPage() {
  const { id } = useParams<{ id: string }>();
  const me = useMe();
  const qc = useQueryClient();
  const [body, setBody] = useState("");
  const [when, setWhen] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "error" | "info"; text: string } | null>(null);
  const draft = useQuery({ queryKey: ["draft", id], queryFn: () => api<Draft>(`/marketing/drafts/${id}`) });
  // Reload the editor when the stored body changes, during render rather than in an effect.
  const [bodyFor, setBodyFor] = useState<string | null>(null);
  if (draft.data && draft.data.body_hash !== bodyFor) {
    setBodyFor(draft.data.body_hash);
    setBody(draft.data.body);
  }

  const done = (text: string) => { setMsg({ kind: "info", text }); qc.invalidateQueries({ queryKey: ["draft", id] }); };
  const fail = (e: unknown) => setMsg({ kind: "error", text: errorText(e) });
  const save = useMutation({ mutationFn: () => patch<Draft>(`/marketing/drafts/${id}`, { body }), onSuccess: () => done("Đã lưu và kiểm tra lại."), onError: fail });
  const act = useMutation({
    mutationFn: ({ path, payload }: { path: string; payload: unknown }) => post<ToolResult | { status: string }>(`/marketing/drafts/${id}/${path}`, payload),
    onSuccess: (r) => done("approval_id" in r ? `${r.summary ?? "Đã tạo yêu cầu"} — xác nhận trong Hộp duyệt.` : `Trạng thái: ${r.status}`),
    onError: fail,
  });

  if (draft.error) return <Alert>{errorText(draft.error)}</Alert>;
  if (!draft.data) return <p className="text-sm text-slate-500">Đang tải…</p>;
  const d = draft.data;
  const dirty = body !== d.body;
  const hash = { body_hash: d.body_hash };
  const approver = can(me, "draft:approve");

  return (
    <>
      <PageTitle sub={<Link className="underline" href="/drafts">← Danh sách</Link>}>
        {d.title} <Badge>{d.status}</Badge>
      </PageTitle>
      {msg && <div className="mb-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={`Soạn thảo · ${d.channel}`} actions={
          can(me, "draft:create") && <Button variant="outline" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>Lưu & kiểm tra</Button>
        }>
          <Textarea aria-label="Nội dung" rows={14} value={body} onChange={(e) => setBody(e.target.value)} />
          <p className="mt-1 text-xs text-slate-500">{body.length} ký tự. Sửa bài đã nộp hoặc đã duyệt sẽ đưa bài về nháp.</p>
        </Card>
        <div className="space-y-4">
          <Card title={`Kiểm tra luật thương hiệu (${d.violations.length} lỗi)`}>
            <Highlighted body={d.body} violations={d.violations} />
            <ul className="mt-3 space-y-1 text-sm" data-testid="draft-violations">
              {d.violations.map((v, i) => <li key={i}><Badge tone="red">{v.code}</Badge> {v.message}</li>)}
              {d.violations.length === 0 && <li className="text-emerald-700">Không có lỗi.</li>}
            </ul>
          </Card>
          <Card title="Quy trình">
            <p className="mb-3 font-mono text-xs text-slate-500">hash nội dung {d.body_hash.slice(0, 12)}</p>
            <div className="flex flex-wrap gap-2">
              {d.status === "draft" && <Button disabled={dirty} onClick={() => act.mutate({ path: "submit", payload: hash })}>Nộp duyệt</Button>}
              {approver && d.status === "submitted" && <>
                <Button disabled={dirty} onClick={() => act.mutate({ path: "approve", payload: hash })}>Duyệt</Button>
                <Button variant="outline" disabled={dirty} onClick={() => act.mutate({ path: "request-changes", payload: { ...hash, note: "Cần sửa" } })}>Yêu cầu sửa</Button>
              </>}
            </div>
            {approver && d.status === "approved" && (
              <div className="mt-3 flex items-end gap-2">
                <Field label="Đăng lúc"><Input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} /></Field>
                <Button disabled={!when} onClick={() => act.mutate({ path: "schedule", payload: { publish_at: new Date(when).toISOString() } })}>Hẹn giờ</Button>
              </div>
            )}
            {d.scheduled_at && <p className="mt-2 text-sm">Hẹn đăng: {fmtDate(d.scheduled_at)}</p>}
            {d.published_at && <p className="mt-2 text-sm">Đã đăng: {fmtDate(d.published_at)} — xem <Link className="underline" href="/feed">Bảng tin</Link></p>}
          </Card>
        </div>
      </div>
    </>
  );
}
