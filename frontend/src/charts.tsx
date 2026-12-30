import { useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, LabelList, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, Empty, Table } from "./ui";

const axis = { tick: { fill: "var(--axis)", fontSize: 11 }, stroke: "var(--grid)", tickLine: false };
const tip = { contentStyle: { background: "var(--tip)", border: "1px solid var(--grid)", borderRadius: 8, fontSize: 12 }, itemStyle: { color: "inherit" } };
const clock = (v: string) => new Date(v).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

type Series = { key: string; label: string };

export function TrendChart({ title, data, series, unit = "", area }: { title: string; data: any[]; series: Series[]; unit?: string; area?: boolean }) {
  const [table, setTable] = useState(false);
  const has = data.some((d) => series.some((s) => d[s.key]));
  const Chart: any = area ? AreaChart : LineChart;
  return (
    <Card title={title} actions={has && <button className="btn-ghost !py-0 text-xs" onClick={() => setTable(!table)}>{table ? "Chart" : "Table"}</button>}>
      {!has ? <Empty>No requests in this time range.</Empty> : table ? (
        <div className="max-h-60 overflow-auto">
          <Table head={["Time", ...series.map((s) => s.label)]}
            rows={data.filter((d) => series.some((s) => d[s.key])).map((d) => [clock(d.time), ...series.map((s) => d[s.key] ?? "—")])} />
        </div>
      ) : (
        <ResponsiveContainer width="100%" height={240}>
          <Chart data={data} margin={{ left: -10, right: 8 }}>
            <CartesianGrid stroke="var(--grid)" vertical={false} />
            <XAxis dataKey="time" tickFormatter={clock} minTickGap={40} {...axis} />
            <YAxis {...axis} unit={unit} width={60} />
            <Tooltip {...tip} labelFormatter={clock} />
            {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} formatter={(v) => <span style={{ color: "var(--axis)" }}>{v}</span>} />}
            {series.map((s, i) => area ? (
              <Area key={s.key} dataKey={s.key} name={s.label} stroke={`var(--s${i + 1})`} fill={`var(--s${i + 1})`} fillOpacity={0.15} strokeWidth={2} isAnimationActive={false} />
            ) : (
              <Line key={s.key} dataKey={s.key} name={s.label} stroke={`var(--s${i + 1})`} strokeWidth={2} dot={{ r: 3 }} connectNulls isAnimationActive={false} />
            ))}
          </Chart>
        </ResponsiveContainer>
      )}
    </Card>
  );
}

const STATUS: Record<string, string> = { success: "var(--good)", failed: "var(--bad)", blocked: "var(--warn)" };

export function BarCard({ title, data, status }: { title: string; data: { name: string; value: number }[]; status?: boolean }) {
  return (
    <Card title={title}>
      {!data.length ? <Empty>No data yet.</Empty> : (
        <ResponsiveContainer width="100%" height={Math.max(120, data.length * 34)}>
          <BarChart data={data} layout="vertical" margin={{ right: 40 }}>
            <XAxis type="number" hide />
            <YAxis type="category" dataKey="name" width={120} {...axis} />
            <Tooltip {...tip} cursor={{ fill: "var(--grid)", opacity: 0.3 }} />
            <Bar dataKey="value" name="Count" barSize={16} radius={[0, 4, 4, 0]} isAnimationActive={false}>
              {data.map((d) => <Cell key={d.name} fill={status ? STATUS[d.name] : "var(--s1)"} />)}
              <LabelList dataKey="value" position="right" fill="var(--axis)" fontSize={11} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      )}
    </Card>
  );
}
