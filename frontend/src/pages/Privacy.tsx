import { useEffect, useState } from "react";
import { api, fmt, qs, useApp, useCan, useLoad } from "../api";
import { BarCard } from "../charts";
import { Async, Badge, Card, ErrorNote, Field, Form, Page, Table, useAction } from "../ui";

export default function Privacy() {
  const { tenant } = useApp();
  const can = useCan();
  const q = qs({ tenant_id: tenant });
  const loaded = useLoad(`/admin/privacy/policy${q}`);
  const stats = useLoad(`/admin/privacy/stats${q}`);
  const [policy, setPolicy] = useState<any>();
  const [preview, setPreview] = useState<any>();
  const [saved, setSaved] = useState(false);
  const { error, run } = useAction();
  useEffect(() => { if (loaded.data) setPolicy(loaded.data.policy); }, [loaded.data]);
  const edit = can("policy:manage");
  const set = (patch: object) => { setSaved(false); setPolicy({ ...policy, ...patch }); };
  const entity = (name: string, patch: object) => set({ entities: { ...policy.entities, [name]: { ...policy.entities[name], ...patch } } });

  return (
    <Page title="Privacy & PII Protection" subtitle="Detection, redaction and output inspection. Automated detection can miss things; review it on your own data.">
      <ErrorNote message={error ?? loaded.error} />
      {policy && (
        <Card title="Recognizers and redaction policy" actions={edit && (
          <div className="flex items-center gap-2">{saved && <Badge value="ok" />}
            <button className="btn" onClick={run(async () => { await api(`/admin/privacy/policy${q}`, "PUT", policy); setSaved(true); })}>Save policy</button></div>
        )}>
          <fieldset disabled={!edit}>
            <Table head={["Category", "Enabled", "Strategy", "Confidence threshold", "Restore in response"]}
              rows={Object.entries<any>(policy.entities).map(([name, p]) => [
                name,
                <input type="checkbox" aria-label={`${name} enabled`} checked={p.enabled} onChange={(e) => entity(name, { enabled: e.target.checked })} />,
                <select className="input !w-auto" value={p.action} onChange={(e) => entity(name, { action: e.target.value })}>
                  {["placeholder", "mask", "remove", "block", "allow"].map((a) => <option key={a}>{a}</option>)}
                </select>,
                <div className="flex items-center gap-2"><input type="range" min="0" max="1" step="0.05" value={p.threshold} onChange={(e) => entity(name, { threshold: +e.target.value })} /><span className="w-8 text-xs">{p.threshold}</span></div>,
                <input type="checkbox" aria-label={`${name} restore`} checked={p.restore} disabled={p.action !== "placeholder"} onChange={(e) => entity(name, { restore: e.target.checked })} />,
              ])} />
            <div className="mt-3 flex flex-wrap items-center gap-4 text-sm">
              <Field label="Output inspection">
                <select className="input" value={policy.output_inspection} onChange={(e) => set({ output_inspection: e.target.value })}>
                  <option value="redact">Redact new PII</option><option value="block">Block response</option><option value="flag">Flag only</option><option value="off">Off</option>
                </select>
              </Field>
              <label className="flex items-center gap-2"><input type="checkbox" checked={policy.restore_placeholders} onChange={(e) => set({ restore_placeholders: e.target.checked })} /> Restore placeholders</label>
              <label className="flex items-center gap-2"><input type="checkbox" checked={policy.allow_client_disable} onChange={(e) => set({ allow_client_disable: e.target.checked })} /> Allow callers to disable redaction</label>
            </div>
          </fieldset>
          <p className="mt-2 text-xs text-slate-500">Placeholder mappings are encrypted, scoped to tenant and request, expire automatically and are deleted when the request ends.</p>
        </Card>
      )}
      <div className="grid gap-3 lg:grid-cols-2">
        {can("inference") && <Card title="Safe redaction preview">
          <Form submit="Preview" className="block" onSubmit={async (f) => setPreview(await api(`/admin/privacy/preview${q}`, "POST", f))}>
            <textarea className="input h-24" name="text" required defaultValue="Customer Rahul Sharma, PAN ABCDE1234F, Account 123456789012." />
          </Form>
          {preview && (preview.blocked ? <p className="mt-2 text-sm text-red-600">Blocked by policy: {preview.entity}</p> : (
            <div className="mt-2 space-y-2">
              <pre className="whitespace-pre-wrap rounded-lg bg-slate-100 p-2 text-xs dark:bg-gray-800">{preview.redacted}</pre>
              <Table head={["Detected", "Confidence", "Characters"]} rows={preview.detections.map((d: any) => [d.entity, d.score, d.length])} />
            </div>
          ))}
          <p className="mt-2 text-xs text-slate-500">Uses the saved policy. Preview text is not stored or logged. Use synthetic data.</p>
        </Card>}
        <Async state={stats}>{(d: any) => <BarCard title={`PII detections, last 7 days (${d.requests_with_pii} requests)`} data={d.counts} />}</Async>
      </div>
      <Async state={stats}>{(d: any) => (
        <Card title="Reported detection errors">
          <Table empty="No errors reported. Reviewers can report them from the Playground." head={["When", "Category", "Error", "Reviewer", "Request"]}
            rows={d.feedback.map((f: any) => [fmt.time(f.created_at), f.entity_type, f.kind.replace("_", " "), f.reviewer, <code className="text-xs">{f.request_id || "—"}</code>])} />
        </Card>
      )}</Async>
    </Page>
  );
}
