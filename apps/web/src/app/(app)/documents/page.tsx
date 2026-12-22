"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { can, useMe } from "@/components/shell";
import { Alert, Badge, Button, Card, Empty, Field, Input, PageTitle, Table } from "@/components/ui";
import { api, errorText, post, upload } from "@/lib/api";

type Doc = { id: string; title: string; topic: string; version: number; status: string; effective_from: string | null };
type Review = { id: string; kind: string; details: Record<string, unknown> };

type Conflict = { value: unknown; document_id: string };

// A conflict review reads "topic · field: value A vs value B"; other kinds fall back to JSON.
function ReviewItem({ r }: { r: Review }) {
  const d = r.details as { topic?: string; conflicts?: Record<string, Conflict[]> };
  if (r.kind === "document_conflict" && d.conflicts) {
    return (
      <>
        <div className="font-medium">Tài liệu mâu thuẫn · chủ đề {d.topic ?? "—"}</div>
        {Object.entries(d.conflicts).map(([field, values]) => (
          <div key={field} className="mt-1 text-xs text-slate-700">
            <span className="font-mono">{field}</span>:{" "}
            {values.map((v, i) => (
              <span key={v.document_id}>
                {i > 0 && " ≠ "}
                <b>{String(v.value)}</b> <span className="text-slate-500">(tài liệu {v.document_id.slice(0, 8)})</span>
              </span>
            ))}
          </div>
        ))}
      </>
    );
  }
  return (
    <>
      <div className="font-medium">{r.kind}</div>
      <pre className="whitespace-pre-wrap text-xs text-slate-600">{JSON.stringify(r.details, null, 1)}</pre>
    </>
  );
}

export default function DocumentsPage() {
  const me = useMe();
  const qc = useQueryClient();
  const manager = can(me, "policy:manage");
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const docs = useQuery({ queryKey: ["documents"], queryFn: () => api<Doc[]>("/hr/documents") });
  const reviews = useQuery({
    queryKey: ["review-items"], enabled: manager, queryFn: () => api<Review[]>("/hr/review-items"),
  });
  const activate = useMutation({
    mutationFn: (id: string) => post<{ status: string; conflicting_keys: string[] }>(`/hr/documents/${id}/activate`),
    onSuccess: (r) => {
      setMsg(r.status === "active"
        ? { kind: "ok", text: "Đã kích hoạt tài liệu." }
        : { kind: "error", text: `Mâu thuẫn với tài liệu đang dùng ở: ${r.conflicting_keys.join(", ")}. Cần người có quyền quyết định.` });
      qc.invalidateQueries();
    },
    onError: (e) => setMsg({ kind: "error", text: errorText(e) }),
  });

  async function onUpload(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const el = e.currentTarget;
    const form = new FormData(el);
    try {
      await upload("/hr/documents", form);
      setMsg({ kind: "ok", text: "Đã tải lên bản nháp. Kiểm tra rồi bấm Kích hoạt." });
      el.reset();
      qc.invalidateQueries({ queryKey: ["documents"] });
    } catch (err) {
      setMsg({ kind: "error", text: errorText(err) });
    }
  }

  return (
    <>
      <PageTitle sub="Trợ lý chỉ trả lời từ tài liệu đang có hiệu lực và luôn kèm nguồn.">Tài liệu chính sách</PageTitle>
      {msg && <div className="mb-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Tài liệu" className="lg:col-span-2">
          {docs.error && <Alert>{errorText(docs.error)}</Alert>}
          {docs.data?.length === 0 && <Empty>Chưa có tài liệu.</Empty>}
          {!!docs.data?.length && (
            <Table head={["Tiêu đề", "Chủ đề", "Phiên bản", "Hiệu lực từ", "Trạng thái", ""]}>
              {docs.data.map((d) => (
                <tr key={d.id}>
                  <td className="px-2 py-2">{d.title}</td>
                  <td className="px-2 py-2 font-mono text-xs">{d.topic}</td>
                  <td className="px-2 py-2">v{d.version}</td>
                  <td className="px-2 py-2">{d.effective_from ?? "—"}</td>
                  <td className="px-2 py-2"><Badge>{d.status}</Badge></td>
                  <td className="px-2 py-2 text-right">
                    {manager && d.status === "draft" && <Button variant="outline" onClick={() => activate.mutate(d.id)}>Kích hoạt</Button>}
                  </td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        {manager && (
          <div className="space-y-4">
            <Card title="Tải tài liệu mới">
              <form onSubmit={onUpload} className="space-y-3">
                <Field label="Tiêu đề"><Input name="title" required maxLength={255} /></Field>
                <Field label="Chủ đề (chữ thường, a-z0-9_)"><Input name="topic" required pattern="[a-z0-9_]+" /></Field>
                <Field label="File (.md, .txt, .pdf, .docx, tối đa 5 MB)"><Input name="file" type="file" required accept=".md,.txt,.pdf,.docx" /></Field>
                <Button type="submit">Tải lên</Button>
              </form>
            </Card>
            <Card title="Cần xác minh">
              {reviews.data?.length === 0 && <Empty>Không có mục nào.</Empty>}
              <ul className="space-y-2 text-sm">
                {reviews.data?.map((r) => (
                  <li key={r.id} className="rounded border border-amber-200 bg-amber-50 p-2">
                    <ReviewItem r={r} />
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        )}
      </div>
    </>
  );
}
