import { X } from "lucide-react";
import { useState } from "react";
import { fmt, qs, useApp, useLoad } from "../api";
import { Async, Badge, Card, Field, Page, Table } from "../ui";

function Lifecycle({ r }: { r: any }) {
  const stages = Object.entries<number>(r.timings);
  const max = Math.max(...stages.map(([, v]) => v), 1);
  return (
    <div className="space-y-1">
      {stages.map(([name, ms]) => (
        <div key={name} className="grid grid-cols-[9rem_1fr_4.5rem] items-center gap-2 text-xs">
          <span>{name.replace(/_/g, " ")}</span>
          <div className="h-2.5"><div className="h-full rounded-r" style={{ width: `${Math.max((ms / max) * 100, 1)}%`, background: "var(--s1)" }} /></div>
          <span className="text-right">{fmt.ms(ms)}</span>
        </div>
      ))}
    </div>
  );
}

export default function Tracing() {
  const { tenant } = useApp();
  const [filters, setFilters] = useState({ q: "", status: "" });
  const [selected, setSelected] = useState<any>();
  const state = useLoad(`/admin/requests${qs({ tenant_id: tenant, limit: 100, ...filters })}`, 15000);
  return (
    <Page title="Request Tracing" subtitle="Sanitized metadata only. Prompts and responses are never stored.">
      <div className="flex flex-wrap gap-2">
        <Field label="Request ID contains"><input className="input" value={filters.q} onChange={(e) => setFilters({ ...filters, q: e.target.value })} /></Field>
        <Field label="Status"><select className="input" value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value })}>
          <option value="">All</option><option>success</option><option>failed</option><option>blocked</option></select></Field>
      </div>
      {selected && (
        <Card title={`Request ${selected.id}`} actions={<button aria-label="Close" className="btn-ghost" onClick={() => setSelected(undefined)}><X className="h-4 w-4" /></button>}>
          <div className="grid gap-4 lg:grid-cols-2">
            <Table head={["Field", "Value"]} rows={[
              ["Tenant ID", <code className="text-xs">{selected.tenant_id}</code>], ["User / application", `${selected.principal} / ${selected.application}`],
              ["Model", selected.model || "not routed"], ["Timestamp", fmt.time(selected.created_at)],
              ["Authentication", <Badge value={selected.auth_status} />], ["Rate limit", <Badge value={selected.rate_limit_status} />],
              ["PII detection", <Badge value={selected.pii_status} />], ["PII categories", Object.entries(selected.pii_counts).map(([k, v]) => `${k} ×${v}`).join(", ") || "—"],
              ["Inference duration", fmt.ms(selected.inference_ms)], ["Total latency", fmt.ms(selected.total_ms)],
              ["Tokens", `${selected.prompt_tokens} in / ${selected.completion_tokens} out`], ["HTTP status", `${selected.http_status}${selected.error_code ? " · " + selected.error_code : ""}`],
              ["Inference", selected.simulated ? <Badge value="simulated" /> : "model"],
            ]} />
            <div><h3 className="mb-2 text-sm font-semibold">Lifecycle (recorded timings)</h3><Lifecycle r={selected} /></div>
          </div>
        </Card>
      )}
      <Card>
        <Async state={state}>{(d: any) => (
          <>
            <Table head={["Request ID", "Time", "Application", "Model", "Status", "HTTP", "PII", "Inference", "Total", "Tokens"]}
              onRow={(i) => setSelected(d.items[i])}
              rows={d.items.map((r: any) => [<code className="text-xs">{r.id.slice(0, 14)}…</code>, fmt.time(r.created_at), r.application || "—", r.model || "—",
                <Badge value={r.status} />, r.http_status, <Badge value={r.pii_status} />, fmt.ms(r.inference_ms), fmt.ms(r.total_ms), r.prompt_tokens + r.completion_tokens])} />
            <p className="mt-2 text-xs text-slate-500">Showing {d.items.length} of {d.total}. Select a row for its lifecycle.</p>
          </>
        )}</Async>
      </Card>
    </Page>
  );
}
