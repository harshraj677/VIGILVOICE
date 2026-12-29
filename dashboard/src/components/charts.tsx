"use client";
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { plural, words } from "@/lib/format";
import type { Count } from "@/lib/stats";

interface Chart { rows: Count[]; head: string; unit: string }

const ink = "var(--muted-foreground)";
function Tip({ active, payload, unit }: { unit: string; active?: boolean; payload?: readonly { payload?: Count }[] }) {
  const row = payload?.[0]?.payload;
  if (!active || !row) return null;
  return <div className="rounded-md border bg-card px-3 py-2 text-sm shadow-md"><p className="font-semibold tabular-nums">{plural(row.count, unit)}</p><p className="text-muted-foreground">{row.label}</p></div>;
}
function AsTable({ rows, head, unit }: Chart) {
  return (
    <details className="mt-3 text-sm print:hidden"><summary className="text-muted-foreground">Show as a table</summary>
      <table className="mt-2 w-full"><thead><tr className="border-b text-left"><th className="py-1 font-medium">{head}</th><th className="py-1 text-right font-medium">{words(unit)}s</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.key} className="border-b last:border-0"><td className="py-1">{r.label}</td><td className="py-1 text-right tabular-nums">{r.count}</td></tr>)}</tbody></table>
    </details>
  );
}
/** Counts by name: horizontal bars, the number at the tip. */
export function Bars({ rows, head, unit = "alert" }: Partial<Pick<Chart, "unit">> & Omit<Chart, "unit">) {
  return (
    <figure>
      <div role="img" aria-label={`${head}: ${rows.map((r) => `${r.label} ${r.count}`).join(", ")}`} style={{ height: rows.length * 34 + 8 }}>
        <ResponsiveContainer>
          <BarChart layout="vertical" data={rows} margin={{ left: 0, right: 34, top: 4, bottom: 4 }} accessibilityLayer={false}>
            <XAxis type="number" hide domain={[0, "dataMax"]} />
            <YAxis type="category" dataKey="label" width={138} axisLine={false} tickLine={false} tick={{ fill: "var(--foreground)", fontSize: 13 }} />
            <Tooltip content={<Tip unit={unit} />} cursor={{ fill: "var(--muted)" }} />
            <Bar dataKey="count" fill="var(--chart)" barSize={16} radius={[0, 4, 4, 0]} isAnimationActive={false}><LabelList dataKey="count" position="right" fill="var(--foreground)" fontSize={13} /></Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <AsTable rows={rows} head={head} unit={unit} />
    </figure>
  );
}
/** Counts by day: columns on one baseline. */
export function Columns({ rows, head, unit = "alert" }: Partial<Pick<Chart, "unit">> & Omit<Chart, "unit">) {
  return (
    <figure>
      <div role="img" aria-label={`${head}, ${rows[0]?.label} to ${rows.at(-1)?.label}. The table below has each value.`} className="h-56">
        <ResponsiveContainer>
          <BarChart data={rows} margin={{ left: -18, right: 4, top: 8, bottom: 0 }} accessibilityLayer={false}>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis dataKey="label" axisLine={{ stroke: "var(--input)" }} tickLine={false} tick={{ fill: ink, fontSize: 12 }} minTickGap={18} />
            <YAxis allowDecimals={false} axisLine={false} tickLine={false} tick={{ fill: ink, fontSize: 12 }} />
            <Tooltip content={<Tip unit={unit} />} cursor={{ fill: "var(--muted)" }} />
            <Bar dataKey="count" fill="var(--chart)" maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <AsTable rows={rows} head={head} unit={unit} />
    </figure>
  );
}
export function Tile({ label, value, note }: { label: string; value: React.ReactNode; note?: React.ReactNode }) {
  return <div className="min-w-0 rounded-lg border bg-card px-4 py-3"><p className="text-sm font-medium text-muted-foreground">{label}</p><p className="mt-1 text-2xl font-semibold">{value}</p>{note && <p className="mt-0.5 text-sm text-muted-foreground">{note}</p>}</div>;
}
