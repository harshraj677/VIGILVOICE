"use client";
import { useId, useState } from "react";
import { Busy, ErrorNote, Select } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useAction } from "@/lib/use-load";
import { useWords } from "@/lib/language";

export interface Field {
  name: string; label: string; kind?: "text" | "area" | "select"; options?: readonly (readonly [string, string])[];
  initial?: string; optional?: boolean; max?: number; hint?: string;
}
/** One question to the officer. What was typed stays if the backend refuses. */
export function Ask({ title, description, fields, submit, destructive, onSubmit, onClose, children }: {
  title: string; description: string; fields: Field[]; submit: string; destructive?: boolean;
  onSubmit: (values: Record<string, string>) => Promise<unknown>; onClose: () => void; children?: React.ReactNode;
}) {
  const { t } = useWords();
  const uid = useId();
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(fields.map((f) => [f.name, f.initial ?? ""])));
  const { busy, error, run } = useAction();
  const [tried, setTried] = useState(false);
  const problem = (f: Field) => {
    const v = (values[f.name] ?? "").trim();
    if (!v) return f.optional ? null : f.kind === "select" ? t("Choose one.") : t("Write at least 3 characters.");
    return f.kind !== "select" && v.length < 3 ? t("Write at least 3 characters.") : null;
  };
  const set = (name: string, v: string) => setValues((x) => ({ ...x, [name]: v }));
  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose(); }}>
      <DialogContent className="max-h-[90vh] overflow-y-auto bg-card">
        <form noValidate className="grid gap-4" onSubmit={async (e) => {
          e.preventDefault();
          setTried(true);
          if (busy || fields.some(problem)) return;
          const clean = Object.fromEntries(Object.entries(values).map(([k, v]) => [k, v.trim()]));
          if (await run(() => onSubmit(clean))) onClose();
        }}>
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>{description}</DialogDescription>
          </DialogHeader>
          {children}
          {fields.map((f) => {
            const id = `${uid}-${f.name}`;
            const wrong = tried ? problem(f) : null;
            const common = { id, value: values[f.name] ?? "", maxLength: f.max ?? 2000, "aria-invalid": wrong ? true : undefined, "aria-describedby": `${id}-note`,
              onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => set(f.name, e.target.value) };
            return (
              <div key={f.name}>
                {f.kind === "select"
                  ? <Select label={f.label} value={values[f.name] ?? ""} onChange={(v) => set(f.name, v)} options={[...(f.initial === undefined ? [["", t("Choose…")] as const] : []), ...(f.options ?? [])]} />
                  : <><Label htmlFor={id} className="mb-1.5">{f.label}{f.optional && <span className="font-normal text-muted-foreground">{t("(optional)")}</span>}</Label>
                    {f.kind === "area" ? <Textarea rows={4} {...common} /> : <Input {...common} />}</>}
                <p id={`${id}-note`} className={wrong ? "mt-1 text-sm text-destructive" : "mt-1 text-sm text-muted-foreground"}>{wrong ?? f.hint}</p>
              </div>
            );
          })}
          {error && <ErrorNote error={error} />}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={busy}>{t("Cancel")}</Button>
            <Button type="submit" variant={destructive ? "destructive" : "default"} disabled={busy}>{busy && <Busy />}{submit}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
