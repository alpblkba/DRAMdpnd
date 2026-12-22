// Routes are resolved only against identifiers of the loaded document. Text from the address that matches none of them is dropped and never shown.
import type { ViewModel } from "./types.ts";

export type Route =
  | { view: "overview" }
  | { view: "comparison"; pair: string | null }
  | { view: "measure"; measure: string | null }
  | { view: "episode"; episode: string | null }
  | { view: "evidence" }
  | { view: "expectations" }
  | { view: "not_found" };

function encode(part: string): string {
  return encodeURIComponent(part).replaceAll("%3A", ":");
}

export function href(document: ViewModel, route: Route): string {
  const { name, capsule_id } = document.sources.capsule;
  const item = route.view === "comparison" ? route.pair : route.view === "measure" ? route.measure : route.view === "episode" ? route.episode : null;
  const view = route.view === "not_found" ? "overview" : route.view;
  return `#/${["capsule", name, capsule_id, view, ...(item === null ? [] : [item])].map(encode).join("/")}`;
}

export function parse(document: ViewModel, hash: string): Route {
  if (hash === "" || hash === "#" || hash === "#/") return { view: "overview" };
  const candidates: Route[] = [
    { view: "overview" }, { view: "evidence" }, { view: "expectations" },
    { view: "comparison", pair: null }, ...document.comparisons.map((item): Route => ({ view: "comparison", pair: item.id })),
    { view: "measure", measure: null }, ...document.measures.map((item): Route => ({ view: "measure", measure: item.output_key })),
    { view: "episode", episode: null }, ...(document.episodes?.runs ?? []).flatMap((row) => row.episodes.map((item): Route => ({ view: "episode", episode: item.id }))),
  ];
  const plain = (text: string): string | null => {
    try {
      return decodeURIComponent(text);
    } catch {
      return null;
    }
  };
  const given = hash.slice(1).split("/").map(plain).join("\n");
  const { name, capsule_id } = document.sources.capsule;
  if (given === ["", "capsule", name, capsule_id].join("\n")) return { view: "overview" };
  return candidates.find((route) => href(document, route).slice(1).split("/").map(plain).join("\n") === given) ?? { view: "not_found" };
}
