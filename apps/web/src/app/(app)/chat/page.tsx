"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRef, useState } from "react";
import { Alert, Button, Card, PageTitle, Textarea } from "@/components/ui";
import { errorText, post } from "@/lib/api";

type Turn = {
  role: "user" | "assistant";
  text: string;
  steps?: string[];
  approvals?: { id: string; summary: string | null; hash_prefix: string | null }[];
  pending?: boolean;
};

const TOOL_LABEL: Record<string, string> = {
  search_policies: "tra tài liệu chính sách", get_leave_balance: "xem số ngày phép",
  request_leave: "soạn đơn nghỉ", upload_invoice: "nhận hóa đơn", draft_post: "soạn bài nháp",
};

export default function ChatPage() {
  const qc = useQueryClient();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [conversation, setConversation] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [decided, setDecided] = useState<Record<string, string>>({});
  const busy = turns.some((t) => t.pending);
  const end = useRef<HTMLDivElement>(null);

  function update(fn: (t: Turn) => Turn) {
    setTurns((all) => all.map((t, i) => (i === all.length - 1 ? fn(t) : t)));
    setTimeout(() => end.current?.scrollIntoView({ behavior: "smooth" }), 0);
  }

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const message = text.trim();
    if (!message || busy) return;
    setText("");
    setError(null);
    setTurns((t) => [...t, { role: "user", text: message }, { role: "assistant", text: "", steps: [], approvals: [], pending: true }]);
    try {
      const job = await post<{ job_id: string; conversation_id: string }>("/chat", {
        message, ...(conversation ? { conversation_id: conversation } : {}),
      });
      setConversation(job.conversation_id);
      const source = new EventSource(`/api/chat/stream?job_id=${job.job_id}`);
      source.onmessage = (ev) => {
        const event = JSON.parse(ev.data);
        if (event.type === "tool") {
          update((t) => ({ ...t, steps: [...(t.steps ?? []), TOOL_LABEL[event.tool] ?? event.tool] }));
        } else if (event.type === "approval") {
          update((t) => ({ ...t, approvals: [...(t.approvals ?? []),
            { id: event.approval_id, summary: event.summary, hash_prefix: event.hash_prefix }] }));
        } else if (event.type === "done" || event.type === "timeout") {
          update((t) => ({ ...t, text: event.text ?? "Hết thời gian chờ, hãy thử lại.", pending: false }));
          source.close();
          qc.invalidateQueries({ queryKey: ["approvals"] });
        }
      };
      source.onerror = () => {
        source.close();
        update((t) => ({ ...t, text: t.text || "Mất kết nối, hãy thử lại.", pending: false }));
      };
    } catch (err) {
      setError(errorText(err));
      setTurns((t) => t.slice(0, -1));
    }
  }

  async function decide(id: string, ok: boolean) {
    try {
      const r = await post<{ message: string }>(`/approvals/${id}/${ok ? "approve" : "reject"}`);
      setDecided((d) => ({ ...d, [id]: ok ? "Đã xác nhận" : "Đã hủy" }));
      setTurns((t) => [...t, { role: "assistant", text: r.message }]);
    } catch (err) {
      setError(errorText(err));
    }
  }

  return (
    <>
      <PageTitle sub="Trợ lý chỉ soạn sẵn; mọi thay đổi cần bạn xác nhận.">Trò chuyện</PageTitle>
      <Card>
        <div className="max-h-[60vh] min-h-[40vh] space-y-3 overflow-y-auto" aria-live="polite">
          {turns.length === 0 && <p className="text-sm text-slate-500">Ví dụ: “Tôi còn mấy ngày phép?”, “Chính sách nghỉ phép năm là gì?”</p>}
          {turns.map((t, i) => (
            <div key={i} className={t.role === "user" ? "text-right" : ""}>
              <div className={`inline-block max-w-[85%] whitespace-pre-wrap rounded-lg px-3 py-2 text-left text-sm ${t.role === "user" ? "bg-slate-900 text-white" : "bg-slate-100"}`}>
                {t.pending && !t.text && (
                  <span className="text-slate-500">Đang xử lý{t.steps?.length ? `: ${t.steps.at(-1)}` : ""}…</span>
                )}
                {t.text}
                {t.approvals?.map((a) => (
                  <div key={a.id} className="mt-2 rounded border border-amber-300 bg-amber-50 p-2" data-testid="chat-approval">
                    <div className="font-medium">Chờ xác nhận: {a.summary}</div>
                    <div className="font-mono text-xs text-slate-500">hash {a.hash_prefix}</div>
                    {decided[a.id] ? (
                      <div className="mt-1 text-xs font-medium">{decided[a.id]}</div>
                    ) : (
                      <div className="mt-1 flex gap-1">
                        <Button onClick={() => decide(a.id, true)}>Xác nhận</Button>
                        <Button variant="outline" onClick={() => decide(a.id, false)}>Hủy</Button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          ))}
          <div ref={end} />
        </div>
        {error && <div className="mt-2"><Alert>{error}</Alert></div>}
        <form onSubmit={send} className="mt-3 flex gap-2">
          <Textarea aria-label="Tin nhắn" rows={2} value={text} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) send(e); }} placeholder="Nhập câu hỏi…" />
          <Button type="submit" disabled={busy || !text.trim()}>Gửi</Button>
        </form>
        <p className="mt-2 text-xs text-slate-500">Yêu cầu chờ duyệt cũng hiện ở <Link className="underline" href="/approvals">Hộp duyệt</Link>.</p>
      </Card>
    </>
  );
}
