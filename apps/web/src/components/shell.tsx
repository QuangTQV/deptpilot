"use client";

import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, type ReactNode } from "react";
import { api, post } from "@/lib/api";
import type { Me } from "@/lib/types";

const MeContext = createContext<Me | null>(null);

export function useMe(): Me {
  const me = useContext(MeContext);
  if (!me) throw new Error("useMe outside the app shell");
  return me;
}

export function can(me: Me, permission: string): boolean {
  return me.permissions.includes(permission) || me.permissions.includes("user:admin");
}

// The menu only hides what the API would refuse anyway (spec 4.11).
const NAV: { href: string; label: string; perm?: string }[] = [
  { href: "/approvals", label: "Hộp duyệt" },
  { href: "/chat", label: "Trò chuyện", perm: "chat:use" },
  { href: "/leaves", label: "Nghỉ phép", perm: "leave:read_own" },
  { href: "/documents", label: "Tài liệu chính sách", perm: "policy:read" },
  { href: "/invoices", label: "Hóa đơn", perm: "invoice:read" },
  { href: "/orders", label: "Đơn đặt hàng", perm: "po:read" },
  { href: "/drafts", label: "Bài nháp", perm: "draft:read" },
  { href: "/feed", label: "Bảng tin (sandbox)", perm: "draft:read" },
  { href: "/campaigns", label: "Phân tích chiến dịch", perm: "metrics:upload" },
  { href: "/audit", label: "Nhật ký audit", perm: "audit:read" },
  { href: "/admin", label: "Quản trị", perm: "user:admin" },
];

const ROLE: Record<string, string> = {
  employee: "Nhân viên", staff: "Chuyên viên", manager: "Quản lý", admin: "Quản trị",
};

export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/me") });

  if (me.isLoading) return <p className="p-8 text-sm text-slate-500">Đang tải…</p>;
  if (!me.data) return <p className="p-8 text-sm text-slate-500">Đang chuyển tới trang đăng nhập…</p>;
  const user = me.data;

  return (
    <MeContext.Provider value={user}>
      <div className="flex min-h-screen">
        <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200 bg-white md:flex">
          <div className="border-b px-4 py-4">
            <div className="font-semibold">DeptPilot</div>
            <div className="text-xs text-slate-500">{user.name}</div>
            <div className="text-xs text-slate-500">{user.department} · {ROLE[user.role] ?? user.role}</div>
          </div>
          <nav className="flex-1 space-y-0.5 p-2" aria-label="Chính">
            {NAV.filter((n) => !n.perm || can(user, n.perm)).map((n) => (
              <Link key={n.href} href={n.href} className={clsx(
                "block rounded-md px-3 py-1.5 text-sm",
                pathname.startsWith(n.href) ? "bg-slate-900 text-white" : "hover:bg-slate-100",
              )}>{n.label}</Link>
            ))}
          </nav>
          <button className="m-2 rounded-md px-3 py-1.5 text-left text-sm hover:bg-slate-100"
            onClick={async () => { await post("/auth/logout").catch(() => undefined); router.replace("/login"); }}>
            Đăng xuất
          </button>
        </aside>
        <div className="flex-1">
          <div className="flex items-center justify-between border-b bg-white px-4 py-2 md:hidden">
            <span className="font-semibold">DeptPilot</span>
            <select aria-label="Điều hướng" className="rounded border px-2 py-1 text-sm" value={pathname}
              onChange={(e) => router.push(e.target.value)}>
              {NAV.filter((n) => !n.perm || can(user, n.perm)).map((n) =>
                <option key={n.href} value={n.href}>{n.label}</option>)}
            </select>
          </div>
          <main className="mx-auto max-w-6xl p-4 md:p-6">{children}</main>
        </div>
      </div>
    </MeContext.Provider>
  );
}
