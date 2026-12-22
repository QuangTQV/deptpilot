"use client";

import { useQuery } from "@tanstack/react-query";
import { Alert, Badge, Card, Empty, PageTitle, fmtDate } from "@/components/ui";
import { api, errorText } from "@/lib/api";

type Post = { id: string; channel: string; body: string; published_at: string; draft_id: string };

export default function FeedPage() {
  const feed = useQuery({ queryKey: ["feed"], queryFn: () => api<Post[]>("/marketing/feed"), refetchInterval: 15_000 });
  return (
    <>
      <PageTitle sub="Bài đã đăng theo lịch. Đây là bảng tin nội bộ, không đăng lên mạng xã hội thật.">Bảng tin (sandbox)</PageTitle>
      {feed.error && <Alert>{errorText(feed.error)}</Alert>}
      {feed.data?.length === 0 && <Empty>Chưa có bài nào được đăng.</Empty>}
      <div className="space-y-3">
        {feed.data?.map((p) => (
          <Card key={p.id} title={<span><Badge tone="blue">{p.channel}</Badge> <span className="ml-1 text-xs font-normal text-slate-500">{fmtDate(p.published_at)}</span></span>}>
            <p className="whitespace-pre-wrap text-sm">{p.body}</p>
          </Card>
        ))}
      </div>
    </>
  );
}
