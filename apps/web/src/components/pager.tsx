"use client";

import { Button } from "@/components/ui";

export function Pager({ cursor, next, setCursor }: {
  cursor: string[]; next: string | null; setCursor: (c: string[]) => void;
}) {
  if (!cursor.length && !next) return null;
  return (
    <div className="mt-3 flex justify-end gap-2">
      <Button variant="outline" disabled={!cursor.length} onClick={() => setCursor(cursor.slice(0, -1))}>Trang trước</Button>
      <Button variant="outline" disabled={!next} onClick={() => next && setCursor([...cursor, next])}>Trang sau</Button>
    </div>
  );
}
