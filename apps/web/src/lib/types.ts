export type Me = {
  id: string;
  name: string;
  email: string;
  department: string;
  role: string;
  permissions: string[];
};

export type Page<T> = { items: T[]; next_cursor: string | null };

export type Approval = {
  id: string;
  tool_name: string;
  summary: string;
  hash_prefix: string;
  status: string;
  requester_id: string;
  expires_at: string;
  mine: boolean;
};

export type ToolResult = { status: string; approval_id: string; summary: string | null };

export type Leave = {
  id: string;
  employee: string;
  type: string;
  start_date: string;
  end_date: string;
  days: string;
  reason: string | null;
  status: string;
};

export type InvoiceSummary = {
  id: string;
  status: string;
  file_name: string;
  invoice_no: string | null;
  issue_date: string | null;
  total_amount: string | null;
  currency: string | null;
  flags: string[];
};

export type InvoiceLine = Record<string, string | null>;

export type InvoiceDetail = InvoiceSummary & {
  source_type: string | null;
  extracted: (Record<string, string | null> & { lines?: InvoiceLine[] }) | null;
  confidence: Record<string, number> | null;
  fields_hash: string;
  error: string | null;
};

export type Violation = { code: string; message: string; start: number; end: number };

export type Draft = {
  id: string;
  channel: "facebook" | "linkedin" | "email";
  title: string;
  body: string;
  status: string;
  violations: Violation[];
  body_hash: string;
  scheduled_at: string | null;
  published_at: string | null;
};

export type AuditRow = {
  id: number;
  ts: string;
  actor_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  decision: string;
  details: Record<string, unknown>;
  request_id: string | null;
};
