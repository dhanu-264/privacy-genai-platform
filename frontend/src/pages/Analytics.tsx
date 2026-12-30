import { useState } from "react";
import { fmt, qs, useApp, useLoad } from "../api";
import { TrendChart } from "../charts";
import { Async, Card, Page, Stat, Table } from "../ui";
import { Benchmarks } from "./Models";
import { RangeSelect } from "./Overview";

export default function Analytics() {
  const { tenant } = useApp();
  const [hours, setHours] = useState(1);
  const state = useLoad(`/admin/analytics${qs({ tenant_id: tenant, hours })}`, 10000);
  return (
    <Page title="Analytics & Performance" subtitle="Computed from recorded gateway requests" actions={<RangeSelect value={hours} onChange={setHours} />}>
      <Async state={state}>{(d: any) => {
        const s = d.summary, sys = d.system, gpu = sys.gpu?.[0];
        return (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Stat label="P50 latency" value={fmt.ms(s.p50_ms)} /><Stat label="P95 latency" value={fmt.ms(s.p95_ms)} />
              <Stat label="P99 latency" value={fmt.ms(s.p99_ms)} /><Stat label="Time to first token (P50)" value={fmt.ms(s.ttft_p50_ms)} />
              <Stat label="Tokens / second" value={fmt.num(s.tokens_per_second)} hint="completion tokens per inference second" />
              <Stat label="Concurrent requests" value={d.concurrent} hint="this gateway process" />
              <Stat label="Error rate" value={fmt.pct(s.error_rate * 100)} hint="failed, excluding blocked" />
              <Stat label="CPU (gateway)" value={fmt.pct(sys.cpu_percent)} />
              <Stat label="RAM (gateway)" value={fmt.pct(sys.memory_percent)} hint={`${fmt.num(sys.memory_used_mb)} MB used`} />
              <Stat label="GPU memory" value={gpu ? `${gpu.memory_used_mb} / ${gpu.memory_total_mb} MB` : "Not available"} />
            </div>
            <div className="grid gap-3 lg:grid-cols-2">
              <TrendChart title="Requests per minute" data={d.series} series={[{ key: "rpm", label: "Requests/min" }]} area />
              <TrendChart title="Errors" data={d.series} series={[{ key: "errors", label: "Failed requests" }]} area />
            </div>
            <Card title="Model throughput">
              <Table head={["Model", "Requests", "Tokens/s", "TTFT P50", "P50", "P95", "P99", "Error rate"]} rows={d.by_model.map((m: any) =>
                [m.model, m.total, fmt.num(m.tokens_per_second), fmt.ms(m.ttft_p50_ms), fmt.ms(m.p50_ms), fmt.ms(m.p95_ms), fmt.ms(m.p99_ms), fmt.pct(m.error_rate * 100)])} />
            </Card>
            <Benchmarks />
          </>
        );
      }}</Async>
    </Page>
  );
}
