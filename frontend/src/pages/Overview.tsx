import { useState } from "react";
import { fmt, qs, useApp, useLoad } from "../api";
import { BarCard, TrendChart } from "../charts";
import { Async, Badge, Card, Page, Stat, Table } from "../ui";

export const RangeSelect = ({ value, onChange }: { value: number; onChange: (v: number) => void }) => (
  <select aria-label="Time range" className="input !w-auto" value={value} onChange={(e) => onChange(+e.target.value)}>
    <option value={1}>Last hour</option><option value={24}>Last 24 hours</option><option value={168}>Last 7 days</option><option value={720}>Last 30 days</option>
  </select>
);

export default function Overview() {
  const { tenant } = useApp();
  const [hours, setHours] = useState(1);
  const state = useLoad(`/admin/overview${qs({ tenant_id: tenant, hours })}`, 10000);
  return (
    <Page title="Overview" subtitle="Traffic, privacy and health for the selected tenant" actions={<RangeSelect value={hours} onChange={setHours} />}>
      <Async state={state}>{(d: any) => {
        const s = d.summary, sys = d.system, m = d.model_availability;
        return (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Stat label="Total requests" value={fmt.num(s.total)} hint={s.simulated_requests ? `${s.simulated_requests} simulated` : undefined} />
              <Stat label="Successful" value={fmt.num(s.successful)} />
              <Stat label="Failed" value={fmt.num(s.failed)} />
              <Stat label="Blocked" value={fmt.num(s.blocked)} />
              <Stat label="PII detections" value={fmt.num(s.pii_detections)} />
              <Stat label="Average latency" value={fmt.ms(s.avg_latency_ms)} hint="successful requests" />
              <Stat label="P95 latency" value={fmt.ms(s.p95_ms)} />
              <Stat label="Tokens processed" value={fmt.num(s.tokens)} />
              <Stat label="Models available" value={`${m.available} / ${m.enabled}`} />
              <Stat label="Gateway CPU" value={fmt.pct(sys.cpu_percent)} />
              <Stat label="Gateway memory" value={fmt.pct(sys.memory_percent)} />
              <Stat label="GPU" value={sys.gpu?.length ? fmt.pct(sys.gpu[0].utilization_percent) : "Not available"} hint={sys.gpu?.length ? undefined : "No GPU visible to gateway"} />
            </div>
            <div className="grid gap-3 lg:grid-cols-2">
              <TrendChart title="Request volume" data={d.series} series={[{ key: "requests", label: "Requests" }]} area />
              <TrendChart title="Latency trend" data={d.series} unit="ms" series={[{ key: "p50", label: "P50" }, { key: "p95", label: "P95" }]} />
              <BarCard title="Model usage" data={d.models} />
              <BarCard title="Request status" data={d.statuses} status />
            </div>
            <div className="grid gap-3 lg:grid-cols-3">
              <Card title="Recent requests" className="lg:col-span-2">
                <Table head={["Time", "Application", "Model", "Status", "Latency"]} rows={d.recent.map((r: any) =>
                  [fmt.time(r.created_at), r.application || "—", r.model || "—", <Badge value={r.status} />, fmt.ms(r.total_ms)])} />
              </Card>
              <Card title="Model health">
                <Table head={["Model", "Status"]} rows={m.models.map((x: any) => [x.name, <Badge value={x.backend === "demo" ? "simulated" : x.status} />])} />
              </Card>
            </div>
          </>
        );
      }}</Async>
    </Page>
  );
}
