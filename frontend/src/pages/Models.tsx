import { useState } from "react";
import { api, fmt, useCan, useLoad } from "../api";
import { Async, Badge, Card, ErrorNote, Field, Form, Page, Table, useAction } from "../ui";

export function Benchmarks() {
  const state = useLoad("/admin/analytics?hours=1");
  return (
    <Card title="Benchmarks: FP16 vs INT8 vs INT4">
      <Async state={state}>{(d: any) => (
        <>
          <Table empty="No benchmark results imported. Run scripts/benchmark.py with --upload; nothing is estimated here."
            head={["Model", "Precision", "Size MB", "RSS MB", "TTFT", "Tokens/s", "Avg latency", "P95", "Quality", "Hardware"]}
            rows={d.benchmarks.map((b: any) => [b.model_name, b.precision, fmt.num(b.metrics.model_size_mb), fmt.num(b.metrics.memory_rss_mb),
              fmt.ms(b.metrics.ttft_ms), fmt.num(b.metrics.tokens_per_second), fmt.ms(b.metrics.latency_avg_ms), fmt.ms(b.metrics.latency_p95_ms),
              b.metrics.quality_score ?? "—", <span className="text-xs">{b.hardware}</span>])} />
          <p className="mt-2 text-xs text-slate-500">Quantization can reduce accuracy. Runtime memory exceeds weight size: context cache and buffers add to it. Quality is a keyword-recall proxy.</p>
        </>
      )}</Async>
    </Card>
  );
}

export default function Models() {
  const state = useLoad("/admin/models");
  const can = useCan();
  const manage = can("models:manage");
  const { error, run } = useAction();
  const [editing, setEditing] = useState<any>();
  const patch = (id: string, body: object) => run(async () => { await api(`/admin/models/${id}`, "PATCH", body); await state.reload(); });
  return (
    <Page title="Model Management" subtitle="Local models only. The gateway never downloads model files.">
      <ErrorNote message={error} />
      <Card>
        <Async state={state}>{(d: any) => (
          <Table head={["Name", "Family", "Params", "Quantization", "Format", "Memory", "Backend", "Status", ...(manage ? ["Actions"] : [])]}
            rows={d.items.map((m: any) => [
              <span className="font-medium">{m.name} {m.is_default && <Badge value="default" />}</span>, m.family, m.parameter_count, m.quantization, m.model_format,
              m.memory_mb ? `${m.memory_mb} MB` : "—", m.backend,
              <Badge value={!m.enabled ? "disabled" : m.backend === "demo" ? "simulated" : m.status} />,
              ...(manage ? [<div className="flex gap-1 whitespace-nowrap">
                <button className="btn-ghost text-xs" onClick={run(async () => { await api(`/admin/models/${m.id}/health`, "POST"); await state.reload(); })}>Health check</button>
                <button className="btn-ghost text-xs" onClick={patch(m.id, { enabled: !m.enabled })}>{m.enabled ? "Disable" : "Enable"}</button>
                {!m.is_default && <button className="btn-ghost text-xs" onClick={patch(m.id, { is_default: true })}>Set default</button>}
                {m.backend !== "demo" && <button className="btn-ghost text-xs" onClick={() => setEditing(m)}>Configure</button>}
              </div>] : []),
            ])} />
        )}</Async>
      </Card>
      {manage && editing && (
        <Card title={`Configure ${editing.name}`} actions={<button className="btn-ghost text-xs" onClick={() => setEditing(undefined)}>Close</button>}>
          <Form key={editing.id} submit="Save" onSubmit={async (f) => {
            await api(`/admin/models/${editing.id}`, "PATCH", { ...f, supports_embeddings: f.supports_embeddings === "on", memory_mb: f.memory_mb ? +f.memory_mb : undefined });
            setEditing(undefined); await state.reload();
          }}>
            {["endpoint", "upstream_name", "family", "parameter_count", "quantization", "memory_mb"].map((k) => (
              <Field key={k} label={k.replace(/_/g, " ")}><input className="input" name={k} defaultValue={editing[k] ?? ""} /></Field>
            ))}
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="supports_embeddings" defaultChecked={editing.supports_embeddings} /> Supports embeddings</label>
          </Form>
        </Card>
      )}
      {manage && (
        <Card title="Register a local model">
          <Form submit="Register" onSubmit={async (f) => {
            await api("/admin/models", "POST", { ...f, memory_mb: f.memory_mb ? +f.memory_mb : null });
            await state.reload();
          }}>
            <Field label="Name"><input className="input" name="name" required /></Field>
            <Field label="Backend"><select className="input" name="backend"><option value="llama_cpp">llama.cpp (GGUF)</option><option value="vllm">vLLM (GPU)</option></select></Field>
            <Field label="Inference endpoint (private network)"><input className="input" name="endpoint" placeholder="http://llama:8080" required /></Field>
            <Field label="Format"><input className="input" name="model_format" defaultValue="GGUF" /></Field>
            <Field label="Family"><input className="input" name="family" placeholder="llama" /></Field>
            <Field label="Parameter count"><input className="input" name="parameter_count" placeholder="3B" /></Field>
            <Field label="Quantization"><input className="input" name="quantization" placeholder="Q4_K_M" /></Field>
            <Field label="Memory (MB)"><input className="input" name="memory_mb" type="number" min="0" /></Field>
          </Form>
        </Card>
      )}
      <Benchmarks />
    </Page>
  );
}
