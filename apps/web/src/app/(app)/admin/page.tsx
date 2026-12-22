"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Alert, Badge, Button, Card, Field, Input, PageTitle, Select, Table } from "@/components/ui";
import { api, errorText, post } from "@/lib/api";

type User = { id: string; email: string; name: string; department: string; role: string; is_active: boolean; telegram_linked: boolean };

export default function AdminPage() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [code, setCode] = useState<string | null>(null);
  const users = useQuery({ queryKey: ["users"], queryFn: () => api<User[]>("/users") });
  const create = useMutation({
    mutationFn: (body: Record<string, string>) => post("/users", body),
    onSuccess: () => { setMsg({ kind: "ok", text: "Đã tạo người dùng." }); qc.invalidateQueries({ queryKey: ["users"] }); },
    onError: (e) => setMsg({ kind: "error", text: errorText(e) }),
  });

  function onCreate(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    create.mutate(Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>);
  }

  return (
    <>
      <PageTitle>Quản trị</PageTitle>
      {msg && <div className="mb-3"><Alert kind={msg.kind}>{msg.text}</Alert></div>}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Người dùng" className="lg:col-span-2">
          {users.error && <Alert>{errorText(users.error)}</Alert>}
          {users.data && (
            <Table head={["Tên", "Email", "Phòng", "Vai trò", "Telegram", ""]}>
              {users.data.map((u) => (
                <tr key={u.id}>
                  <td className="px-2 py-1">{u.name}</td>
                  <td className="px-2 py-1 text-xs">{u.email}</td>
                  <td className="px-2 py-1">{u.department}</td>
                  <td className="px-2 py-1">{u.role}</td>
                  <td className="px-2 py-1">{u.telegram_linked ? <Badge tone="green">đã liên kết</Badge> : "—"}</td>
                  <td className="px-2 py-1">{!u.is_active && <Badge tone="red">khóa</Badge>}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        <div className="space-y-4">
          <Card title="Thêm người dùng">
            <form onSubmit={onCreate} className="space-y-3">
              <Field label="Họ tên"><Input name="name" required /></Field>
              <Field label="Email"><Input name="email" type="email" required /></Field>
              <Field label="Mật khẩu (≥ 12 ký tự)"><Input name="password" type="password" minLength={12} required /></Field>
              <Field label="Phòng ban">
                <Select name="department" className="w-full">{["HR", "ACCOUNTING", "MARKETING", "IT"].map((d) => <option key={d}>{d}</option>)}</Select>
              </Field>
              <Field label="Vai trò">
                <Select name="role" className="w-full">{["employee", "staff", "manager", "admin"].map((r) => <option key={r}>{r}</option>)}</Select>
              </Field>
              <Button type="submit">Tạo</Button>
            </form>
          </Card>
          <Card title="Liên kết Telegram của tôi">
            <p className="mb-2 text-sm text-slate-600">Tạo mã một lần (10 phút), rồi nhắn bot <span className="font-mono">/link MÃ</span>.</p>
            <Button variant="outline" onClick={async () => setCode((await post<{ code: string }>("/me/link-code")).code)}>Tạo mã</Button>
            {code && <p className="mt-2 font-mono text-lg">{code}</p>}
          </Card>
        </div>
      </div>
    </>
  );
}
