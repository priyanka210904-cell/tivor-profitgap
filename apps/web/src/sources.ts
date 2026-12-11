/* The client's systems and accounts (05 §6.3, §6.7.3; actions clients.create `sources` and clients.sources).
 * One editor for the "+ Add client" form on New job and for Settings → Clients. value() is the client's FULL list:
 * a kept source is {id}; a new one is {kind, system, label}; one left out is retired by the server (never deleted). */
import { h, mount } from "@tivor/ui-kit";
import { copy } from "./copy.en";

export type Source = { id: string; kind: string; system: string; label: string | null };
export type SourceItem = { id: string } | { kind: string; system: string; label?: string };

const t = copy.sources;
const kindName = (k: string): string => (t.kinds.find(([v]) => v === k) ?? [k, k])[1];
const softwareName = (s: string): string => (t.software.find(([v]) => v === s) ?? [s, s])[1];

let seq = 0;

export function sourcesEditor(existing: Source[] = []): { el: HTMLElement; value: () => SourceItem[] } {
  const kept = new Map(existing.map((s) => [s.id, s]));
  const fresh: { kind: HTMLSelectElement; software: HTMLSelectElement; label: HTMLInputElement }[] = [];
  const list = h("ul", { class: "rows" });

  const draw = (): void => {
    const items: HTMLElement[] = [];
    for (const s of kept.values()) {
      items.push(h("li", {}, h("div", {},
        h("b", {}, s.label || kindName(s.kind)),
        h("small", {}, s.kind === "accounting" ? `${kindName(s.kind)} · ${softwareName(s.system)}` : kindName(s.kind))),
        h("button", { type: "button", class: "nj-link", onclick: () => { kept.delete(s.id); draw(); } }, t.remove)));
    }
    for (const row of fresh) {
      const n = ++seq;
      const lbl = (id: string, text: string, el: HTMLElement) => h("div", {}, h("label", { class: "lbl", for: id }, text), el);
      row.kind.id = `srcKind${n}`; row.software.id = `srcSoft${n}`; row.label.id = `srcName${n}`;
      const soft = lbl(row.software.id, t.softwareLabel, row.software);
      soft.hidden = row.kind.value !== "accounting";
      row.kind.onchange = () => { soft.hidden = row.kind.value !== "accounting"; };
      items.push(h("li", {}, h("div", { class: "grid3" },
        lbl(row.kind.id, t.kindLabel, row.kind), soft, lbl(row.label.id, t.nameLabel, row.label)),
        h("button", { type: "button", class: "nj-link", onclick: () => { fresh.splice(fresh.indexOf(row), 1); draw(); } }, t.remove)));
    }
    mount(list, ...(items.length ? items : [h("li", {}, h("small", {}, t.empty))]));
  };

  const addRow = (): void => {
    fresh.push({
      kind: h("select", { class: "select" }, ...t.kinds.map(([v, l]) => h("option", { value: v }, l))) as HTMLSelectElement,
      software: h("select", { class: "select" }, ...t.software.map(([v, l]) => h("option", { value: v }, l))) as HTMLSelectElement,
      label: h("input", { class: "input", autocomplete: "off", maxlength: "120", placeholder: t.namePh }) as HTMLInputElement,
    });
    draw();
  };
  if (!existing.length) addRow(); else draw();

  const el = h("fieldset", { class: "nj-sources" },
    h("legend", { class: "lbl" }, t.title), h("p", { class: "nj-help" }, t.help), list,
    h("button", { type: "button", class: "nj-link", onclick: addRow }, t.add));

  const value = (): SourceItem[] => [
    ...[...kept.keys()].map((id) => ({ id })),
    ...fresh.map((r) => {
      const kind = r.kind.value;
      const label = r.label.value.trim();
      return { kind, system: kind === "accounting" ? r.software.value : kind, ...(label ? { label } : {}) };
    }),
  ];
  return { el, value };
}
