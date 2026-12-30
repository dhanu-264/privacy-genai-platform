import { useState } from "react";
import { api, fmt, qs, useApp, useCan, useLoad } from "../api";
import { Async, Badge, Card, ErrorNote, Field, Form, Page, Table, useAction } from "../ui";

export default function Gateway() {
  const { tenant } = useApp();
  const can = useCan();
  const keys = useLoad(`/admin/keys${qs({ tenant_id: tenant })}`);
  const tenants = useLoad("/admin/tenants");
  const models = useLoad("/admin/models");
  const [secret, setSecret] = useState("");
  const { error, run } = useAction();
  const manage = can("tenants:manage");
  const base = `${location.origin}/v1`;
  const current = tenants.data?.items.find((t: any) => t.id === tenant);

  return (
    <Page title="API Gateway" subtitle="OpenAI-compatible endpoint, keys, tenants and quotas">
      <ErrorNote message={error} />
      <Card title="Endpoint">
        <p className="mb-2 text-sm">Base URL <code>{base}</code> · <code>POST /chat/completions</code>, <code>POST /embeddings</code>, <code>GET /models</code></p>
        <pre className="overflow-x-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100">{`from openai import OpenAI

client = OpenAI(base_url="${base}", api_key="YOUR_API_KEY")
response = client.chat.completions.create(
    model="local-model",
    messages=[{"role": "user", "content": "Summarize this document"}],
)`}</pre>
        <p className="mt-2 text-xs text-slate-500">Authentication: applications use hashed, revocable API keys; dashboard users use short-lived JWTs. The gateway enforces both before any request reaches a model server.</p>
      </Card>
      <Card title="API keys">
        <Async state={keys}>{(d: any) => (
          <Table head={["Name", "Application", "Prefix", "Expires", "Status", ""]} rows={d.items.map((k: any) => [
            k.name, k.application, <code>{k.prefix}…</code>, k.expires_at ? fmt.time(k.expires_at) : "Never", <Badge value={k.active ? "active" : "revoked"} />,
            k.active && <button className="btn-ghost text-xs" onClick={run(async () => { if (confirm(`Revoke key "${k.name}"?`)) { await api(`/admin/keys/${k.id}`, "DELETE"); await keys.reload(); } })}>Revoke</button>,
          ])} />
        )}</Async>
        {secret && <div className="my-2 rounded-lg border border-amber-400 bg-amber-50 p-2 text-sm dark:bg-amber-950">Copy this key now; it will not be shown again.<br /><code className="break-all">{secret}</code> <button className="btn-ghost text-xs" onClick={() => setSecret("")}>Dismiss</button></div>}
        <div className="mt-3">
          <Form submit="Create key" onSubmit={async (f) => { setSecret((await api("/admin/keys", "POST", { ...f, tenant_id: tenant, expires_days: +f.expires_days })).secret); await keys.reload(); }}>
            <Field label="Key name"><input className="input" name="name" required /></Field>
            <Field label="Application"><input className="input" name="application" required /></Field>
            <Field label="Expires in (days)"><input className="input" name="expires_days" type="number" defaultValue={90} min={1} max={730} /></Field>
          </Form>
        </div>
      </Card>
      <Card title="Tenants">
        <Async state={tenants}>{(d: any) => (
          <Table head={["Name", "Status", "Req/min", "Tokens/day", "Concurrent", "Model access", ...(manage ? [""] : [])]} rows={d.items.map((t: any) => [
            t.name, <Badge value={t.active ? "active" : "inactive"} />, fmt.num(t.limits?.requests_per_minute), fmt.num(t.limits?.daily_token_quota), t.limits?.max_concurrent,
            t.limits?.allowed_models.join(", ") || "All enabled",
            ...(manage ? [<button className="btn-ghost text-xs" onClick={run(async () => { await api(`/admin/tenants/${t.id}`, "PATCH", { active: !t.active }); await tenants.reload(); })}>{t.active ? "Suspend" : "Activate"}</button>] : []),
          ])} />
        )}</Async>
        {manage && <div className="mt-3"><Form submit="Add tenant (reload to select it)" onSubmit={async (f) => { await api("/admin/tenants", "POST", f); await tenants.reload(); }}>
          <Field label="Tenant name"><input className="input" name="name" required minLength={2} /></Field>
        </Form></div>}
      </Card>
      {current?.limits && (
        <Card title={`Quotas, rate limits and model access: ${current.name}`}>
          {manage ? (
            <Form key={tenant + JSON.stringify(current.limits)} submit="Save limits" onSubmit={async (f) => {
              const allowed = (models.data?.items ?? []).filter((m: any) => f[`m:${m.name}`]).map((m: any) => m.name);
              const nums = Object.fromEntries(["requests_per_minute", "daily_token_quota", "max_concurrent", "max_tokens_per_request"].map((k) => [k, +f[k]]));
              await api(`/admin/tenants/${tenant}/limits`, "PUT", { ...nums, allowed_models: allowed });
              await tenants.reload();
            }}>
              {["requests_per_minute", "daily_token_quota", "max_concurrent", "max_tokens_per_request"].map((k) => (
                <Field key={k} label={k.replace(/_/g, " ")}><input className="input" type="number" min={1} name={k} defaultValue={current.limits[k]} required /></Field>
              ))}
              <div className="col-span-full flex flex-wrap gap-3 text-sm">
                <span className="text-slate-500">Allowed models (none ticked = all):</span>
                {models.data?.items.map((m: any) => <label key={m.id} className="flex items-center gap-1"><input type="checkbox" name={`m:${m.name}`} defaultChecked={current.limits.allowed_models.includes(m.name)} />{m.name}</label>)}
              </div>
            </Form>
          ) : <p className="text-sm text-slate-500">Only a platform administrator can change quotas.</p>}
        </Card>
      )}
    </Page>
  );
}
