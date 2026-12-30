import { Link } from "react-router-dom";
import { api, useApp, useCan, useLoad } from "../api";
import { Async, Badge, Card, ErrorNote, Field, Form, Page, Table, useAction } from "../ui";

const ROLES = ["platform_admin", "tenant_admin", "auditor", "developer"];
const MATRIX: [string, boolean[]][] = [
  ["Run inference", [true, true, false, true]], ["View dashboards", [true, true, true, true]], ["Traces and audit logs", [true, true, true, false]],
  ["API keys, privacy policy, users", [true, true, false, false]], ["Models, tenants, quotas, settings", [true, false, false, false]],
];

export default function Settings() {
  const { me, tenant } = useApp();
  const can = useCan();
  const settings = useLoad("/admin/settings");
  const users = useLoad(can("users:manage") ? "/admin/users" : null);
  const { error, run } = useAction();
  return (
    <Page title="Settings" subtitle="Organization, access control and runtime configuration">
      <ErrorNote message={error} />
      <Async state={settings}>{(d: any) => (
        <div className="grid gap-3 lg:grid-cols-2">
          <Card title="Organization">
            {can("settings:manage") ? (
              <Form key={d.organization.name} submit="Save" className="grid gap-2" onSubmit={async (f) => {
                await api("/admin/settings", "PATCH", { name: f.name, request_retention_days: +f.days }); await settings.reload(); }}>
                <Field label="Organization name"><input className="input" name="name" defaultValue={d.organization.name} required /></Field>
                <Field label="Request metadata retention (days)"><input className="input" name="days" type="number" defaultValue={d.organization.request_retention_days} min={1} max={3650} /></Field>
              </Form>
            ) : <p className="text-sm">{d.organization.name} · retention {d.organization.request_retention_days} days</p>}
            {can("settings:manage") && <button className="btn-ghost mt-2 text-xs" onClick={run(async () => {
              if (confirm("Delete request metadata older than the retention period?")) alert(`Deleted ${(await api("/admin/retention/purge", "POST")).deleted} records`); })}>Purge expired request metadata</button>}
            <div className="mt-3 flex flex-wrap gap-3 text-sm text-indigo-600">
              <Link to={can("keys:manage") ? "/gateway" : "/"}>Tenants & API</Link><Link to="/models">Inference backends</Link><Link to="/privacy">Privacy policies</Link>
            </div>
          </Card>
          <Card title="Logging, API, backend and deployment (set by environment)">
            <Table head={["Setting", "Value"]} rows={Object.entries<any>(d.runtime).map(([k, v]) => [k.replace(/_/g, " "), <code className="break-all text-xs">{Array.isArray(v) ? v.join(", ") : String(v)}</code>])} />
          </Card>
        </div>
      )}</Async>
      <Card title="Role-based access control">
        <Table head={["Permission", ...ROLES.map((r) => r.replace("_", " "))]} rows={MATRIX.map(([name, v]) => [name, ...v.map((x) => (x ? "✓" : "—"))])} />
        <p className="mt-2 text-xs text-slate-500">API keys can only call inference endpoints. All checks are enforced by the backend.</p>
      </Card>
      {can("users:manage") && (
        <Card title="Users">
          <Async state={users}>{(d: any) => (
            <Table head={["Email", "Role", "Tenant", "Status", ""]} rows={d.items.map((u: any) => [
              u.email, u.role, me.tenants.find((t) => t.id === u.tenant_id)?.name ?? "Organization", <Badge value={u.active ? "active" : "inactive"} />,
              u.email !== me.email && <button className="btn-ghost text-xs" onClick={run(async () => { await api(`/admin/users/${u.id}`, "PATCH", { active: !u.active }); await users.reload(); })}>{u.active ? "Deactivate" : "Activate"}</button>,
            ])} />
          )}</Async>
          <div className="mt-3">
            <Form submit="Add user" onSubmit={async (f) => {
              await api("/admin/users", "POST", { ...f, tenant_id: f.role === "platform_admin" || f.scope === "org" ? null : tenant }); await users.reload(); }}>
              <Field label="Email"><input className="input" name="email" type="email" required /></Field>
              <Field label="Temporary password (12+)"><input className="input" name="password" type="password" minLength={12} required autoComplete="new-password" /></Field>
              <Field label="Role"><select className="input" name="role" defaultValue="developer">{ROLES.filter((r) => !me.tenant_id || r !== "platform_admin").map((r) => <option key={r}>{r}</option>)}</select></Field>
              <Field label="Scope"><select className="input" name="scope"><option value="tenant">Selected tenant</option>{!me.tenant_id && <option value="org">Organization-wide (auditor)</option>}</select></Field>
            </Form>
          </div>
        </Card>
      )}
    </Page>
  );
}
