import { Download, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { api, call, fmt, qs, useApp, useCan, useLoad } from "../api";
import { Async, Card, ErrorNote, Field, Form, Page, Table, useAction } from "../ui";

export default function Audit() {
  const { tenant, me } = useApp();
  const can = useCan();
  const [f, setF] = useState({ tenant_id: tenant, category: "", model: "", status: "", pii: "", application: "", start: "", end: "" });
  const iso = (v: string) => (v ? new Date(v).toISOString() : "");
  const params = { ...f, start: iso(f.start), end: iso(f.end) };
  const state = useLoad(`/admin/audit${qs({ ...params, limit: 200 })}`);
  const settings = useLoad("/admin/settings");
  const [chain, setChain] = useState<any>();
  const { error, run } = useAction();
  const download = (format: string) => run(async () => {
    const blob = await (await call(`/admin/audit/export${qs({ ...params, format })}`)).blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = `audit.${format}`; a.click();
    URL.revokeObjectURL(a.href);
  });
  const input = (key: keyof typeof f, label: string, type = "text") => (
    <Field label={label}><input className="input" type={type} value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })} /></Field>
  );
  const select = (key: keyof typeof f, label: string, options: [string, string][]) => (
    <Field label={label}><select className="input" value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })}>
      {options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></Field>
  );

  return (
    <Page title="Audit Logs" subtitle="Append-only, HMAC-chained records of requests, security events and administrative actions"
      actions={<div className="flex flex-wrap gap-2">
        {!me.tenant_id && <button className="btn-ghost" onClick={run(async () => setChain(await api("/admin/audit/verify")))}><ShieldCheck className="h-4 w-4" />Verify integrity</button>}
        <button className="btn-ghost" onClick={download("csv")}><Download className="h-4 w-4" />CSV</button>
        <button className="btn-ghost" onClick={download("json")}><Download className="h-4 w-4" />JSON</button>
      </div>}>
      <ErrorNote message={error} />
      {chain && <div className={`card text-sm ${chain.valid ? "text-green-700 dark:text-green-300" : "text-red-600"}`}>
        {chain.valid ? `Chain intact: ${chain.checked} events. Head hash ${chain.head_hash.slice(0, 16)}…` : `Chain broken at event ${chain.first_bad_seq}.`}</div>}
      <Card>
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          {input("start", "From", "datetime-local")}{input("end", "To", "datetime-local")}
          {select("tenant_id", "Tenant", [...(me.tenant_id ? [] : [["", "All (incl. organisation events)"] as [string, string]]), ...me.tenants.map((t) => [t.id, t.name] as [string, string])])}
          {select("category", "Event type", [["", "All"], ["request", "Requests"], ["admin", "Administrative actions"], ["security", "Security"]])}
          {input("model", "Model")}
          {select("status", "Request status", [["", "All"], ["success", "success"], ["failed", "failed"], ["blocked", "blocked"]])}
          {select("pii", "PII detection", [["", "All"], ["detected", "Detected"], ["none", "Not detected"]])}
          {input("application", "Application")}
        </div>
      </Card>
      <Card>
        <Async state={state}>{(d: any) => (
          <Table empty="No audit events match these filters." head={["#", "Time", "Type", "Actor", "Action", "Target", "Details", "Hash"]}
            rows={d.items.map((e: any) => [e.seq, <span className="whitespace-nowrap">{fmt.time(e.ts)}</span>, e.category, e.actor, e.action,
              <code className="text-xs">{e.target.slice(0, 14)}</code>, <code className="block max-w-xs break-all text-xs">{JSON.stringify(e.details)}</code>, <code className="text-xs">{e.hash.slice(0, 8)}</code>])} />
        )}</Async>
      </Card>
      <Card title="Retention">
        <p className="mb-2 text-sm">Request metadata is kept for <strong>{settings.data?.organization.request_retention_days ?? "—"} days</strong>. Audit events are never deleted by the application.</p>
        {can("settings:manage") && <Form submit="Update retention" onSubmit={async (v) => { await api("/admin/settings", "PATCH", { request_retention_days: +v.days }); await settings.reload(); }}>
          <Field label="Request retention (days)"><input className="input" name="days" type="number" min={1} max={3650} required /></Field>
        </Form>}
      </Card>
    </Page>
  );
}
