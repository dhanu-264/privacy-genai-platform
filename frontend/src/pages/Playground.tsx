import { FileText, Send, ThumbsDown } from "lucide-react";
import { useEffect, useState } from "react";
import { api, call, fmt, qs, useApp, useLoad } from "../api";
import { Badge, Card, Empty, ErrorNote, Field, Page, Table } from "../ui";

const SAMPLES: [string, string][] = [
  ["Banking document summary", "Summarise this note: Customer Rahul Sharma, PAN ABCDE1234F, Account 123456789012, requests a top-up loan of INR 3,00,000 for education."],
  ["Financial statement analysis", "Analyse: Revenue INR 120 crore (prior 100), operating expenses INR 90 crore (prior 82), receivables days 74 (prior 58). What needs attention?"],
  ["Healthcare document summary", "Summarise: Patient name: Meera Iyer, MRN: HSP-0045821. Admitted with fever for 3 days, treated with IV fluids, discharged stable. Follow up in one week."],
  ["Internal policy assistant", "Our policy says lost laptops must be reported within 24 hours. Draft a short reminder to staff, with contact security@example.com."],
];

export default function Playground() {
  const { tenant, me } = useApp();
  const models = useLoad<{ data: any[] }>("/v1/models");
  const policy = useLoad(`/admin/privacy/policy${qs({ tenant_id: tenant })}`);
  const [tab, setTab] = useState<"chat" | "loan">("chat");
  const [model, setModel] = useState("");
  const [prompt, setPrompt] = useState("");
  const [redact, setRedact] = useState(true);
  const [stream, setStream] = useState(true);
  const [answer, setAnswer] = useState("");
  const [sent, setSent] = useState("");
  const [meta, setMeta] = useState<any>();
  const [usage, setUsage] = useState<any>();
  const [file, setFile] = useState<File>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [flagged, setFlagged] = useState("");

  useEffect(() => {
    const list = models.data?.data ?? [];
    if (!model && list.length) setModel((list.find((m) => m.default) ?? list[0]).id);
  }, [models.data, model]);

  const headers: Record<string, string> = { "X-Include-Privacy-Preview": "true", ...(me.tenant_id ? {} : { "X-Tenant-ID": tenant }) };

  async function run(fn: () => Promise<void>) {
    setBusy(true); setError(undefined); setAnswer(""); setMeta(undefined); setUsage(undefined); setFlagged("");
    try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  function take(body: any) {
    setAnswer(body.choices[0].message.content); setMeta(body.x_gateway); setUsage(body.usage);
  }

  const chat = () => run(async () => {
    setSent(prompt);
    const res = await call("/v1/chat/completions", {
      method: "POST",
      headers: { ...headers, ...(redact ? {} : { "X-PII-Redaction": "off" }) },
      json: { model, messages: [{ role: "user", content: prompt }], stream, ...(stream ? { stream_options: { include_usage: true } } : {}) },
    });
    if (!stream) return take(await res.json());
    const reader = res.body!.getReader(), decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split("\n\n");
      buffer = events.pop()!;
      for (const line of events) {
        const data = line.replace(/^data: /, "");
        if (data === "[DONE]") continue;
        const event = JSON.parse(data);
        if (event.error) throw new Error(event.error.message);
        const piece = event.choices?.[0]?.delta?.content;
        if (piece) setAnswer((a) => a + piece);
        if (event.x_gateway) setMeta(event.x_gateway);
        if (event.usage) setUsage(event.usage);
      }
    }
  });

  const loan = (useSample: boolean) => run(async () => {
    const upload = useSample ? new File([await (await fetch("/synthetic_loan_application.txt")).text()], "synthetic_loan_application.txt", { type: "text/plain" }) : file!;
    const form = new FormData();
    form.append("file", upload);
    setSent(`Loan application: ${upload.name}`);
    take(await (await call(`/v1/documents/loan-summary${qs({ model })}`, { method: "POST", headers, body: form })).json());
  });

  const report = async (kind: string, entity: string) => {
    try {
      await api(`/admin/privacy/feedback${qs({ tenant_id: tenant })}`, "POST", { entity_type: entity, kind, request_id: meta.request_id });
      setFlagged(`Recorded ${kind.replace("_", " ")} for ${entity}.`);
    } catch (e) { setError((e as Error).message); }
  };
  const canDisable = policy.data?.policy.allow_client_disable;

  return (
    <Page title="AI Playground" subtitle="Every request goes through the same gateway pipeline as API clients">
      <div className="flex gap-2">
        <button className={tab === "chat" ? "btn" : "btn-ghost"} onClick={() => setTab("chat")}><Send className="h-4 w-4" /> Chat</button>
        <button className={tab === "loan" ? "btn" : "btn-ghost"} onClick={() => setTab("loan")}><FileText className="h-4 w-4" /> Banking loan demo</button>
      </div>
      <ErrorNote message={error ?? models.error} />
      <div className="grid gap-3 lg:grid-cols-3">
        <div className="min-w-0 space-y-3 lg:col-span-2">
          <Card>
            <Field label="Model">
              <select className="input mb-3" value={model} onChange={(e) => setModel(e.target.value)}>
                {models.data?.data.map((m) => <option key={m.id} value={m.id}>{m.id}{m.simulated ? " (simulated)" : ""}</option>)}
              </select>
            </Field>
            {tab === "chat" ? (
              <>
                <div className="mb-2 flex flex-wrap gap-1.5">{SAMPLES.map(([name, text]) => <button key={name} className="btn-ghost text-xs" onClick={() => setPrompt(text)}>{name}</button>)}</div>
                <textarea className="input h-32" placeholder="Ask the local model… (use synthetic data while testing)" value={prompt} onChange={(e) => setPrompt(e.target.value)} />
                <div className="mt-2 flex flex-wrap items-center gap-4 text-sm">
                  <label className="flex items-center gap-1.5" title={canDisable ? "" : "Tenant policy requires redaction"}>
                    <input type="checkbox" checked={redact} disabled={!canDisable} onChange={(e) => setRedact(e.target.checked)} /> PII redaction{!canDisable && " (required by policy)"}
                  </label>
                  <label className="flex items-center gap-1.5"><input type="checkbox" checked={stream} onChange={(e) => setStream(e.target.checked)} /> Stream</label>
                  <button className="btn ml-auto" disabled={busy || !prompt.trim() || !model} onClick={chat}><Send className="h-4 w-4" />{busy ? "Working…" : "Send"}</button>
                </div>
              </>
            ) : (
              <div className="space-y-2 text-sm">
                <p>Upload a <strong>synthetic</strong> loan application (.txt, .pdf, .docx). The text is redacted before the model sees it. The summary never makes a credit decision.</p>
                <input type="file" accept=".txt,.pdf,.docx" onChange={(e) => setFile(e.target.files?.[0])} className="block w-full text-sm" />
                <div className="flex gap-2">
                  <button className="btn" disabled={busy || !file || !model} onClick={() => loan(false)}>Summarise upload</button>
                  <button className="btn-ghost" disabled={busy || !model} onClick={() => loan(true)}>Use synthetic sample</button>
                </div>
              </div>
            )}
          </Card>
          <Card title="Response" actions={meta?.simulated && <Badge value="simulated" />}>
            {sent && <p className="mb-2 rounded-lg bg-slate-100 p-2 text-xs dark:bg-gray-800">{sent}</p>}
            {answer ? <div className="whitespace-pre-wrap text-sm">{answer}</div> : <Empty>{busy ? "Waiting for the model…" : "No response yet."}</Empty>}
            {!busy && meta && stream && tab === "chat" && policy.data?.policy.output_inspection !== "off" && redact &&
              <p className="mt-2 text-xs text-slate-500">Output inspection is on, so the answer was fully checked before it was streamed.</p>}
          </Card>
        </div>
        <div className="min-w-0 space-y-3">
          <Card title="Request details">
            {!meta ? <Empty>Send a request to see its trace.</Empty> : (
              <Table head={["Field", "Value"]} rows={[
                ["Request ID", <code className="break-all text-xs">{meta.request_id}</code>], ["Model", meta.model],
                ["Latency", fmt.ms(meta.latency_ms)], ["First token", fmt.ms(meta.ttft_ms)],
                ["Tokens", usage ? `${usage.prompt_tokens} in / ${usage.completion_tokens} out${meta.usage_estimated ? " (estimated)" : ""}` : "—"],
                ["PII", <Badge value={meta.pii.status} />],
              ]} />
            )}
          </Card>
          {meta && (
            <>
              <Card title="Detected PII">
                {Object.keys(meta.pii.categories).length === 0 ? <p className="text-sm text-slate-500">None detected.</p> :
                  <Table head={["Category", "Count", "Review"]} rows={Object.entries(meta.pii.categories).map(([k, v]) =>
                    [k, v as number, <button className="btn-ghost text-xs" onClick={() => report("false_positive", k)}><ThumbsDown className="h-3 w-3" />Wrong</button>])} />}
                <label className="label mt-2">Missed something?</label>
                <select className="input" value="" onChange={(e) => report("false_negative", e.target.value)}>
                  <option value="">Report a missed category…</option>
                  {Object.keys(policy.data?.policy.entities ?? {}).map((e) => <option key={e}>{e}</option>)}
                </select>
                {flagged && <p className="mt-1 text-xs text-green-600">{flagged}</p>}
              </Card>
              {meta.redacted_prompt_preview && <Card title="What the model received"><pre className="max-h-64 overflow-auto whitespace-pre-wrap text-xs">{meta.redacted_prompt_preview}</pre></Card>}
              <Card title="Processing trace">
                <Table head={["Stage", "Time"]} rows={Object.entries(meta.timings).map(([k, v]) => [k.replace(/_/g, " "), fmt.ms(v as number)])} />
              </Card>
            </>
          )}
        </div>
      </div>
    </Page>
  );
}
