// The one place that creates elements. Text is set with textContent, attributes come from an allowlist and a link target has one of two forms.
import type { Mark } from "../model/mark.ts";

const ATTRIBUTES = ["class", "id", "scope", "role", "tabindex", "lang", "colspan", "open", "aria-label", "aria-labelledby", "aria-current", "aria-pressed", "aria-hidden", "aria-live"] as const;
const DRAWING = ["class", "viewBox", "width", "height", "x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r", "d", "text-anchor", "dominant-baseline", "role", "aria-labelledby", "aria-label", "aria-hidden", "id"];
const ROUTE = /^#\/[^\s]*$/;
const RELATIVE_FILE = /^(?:\.\.\/)*[\w-][\w.-]*(?:\/[\w-][\w.-]*)*$/;

export type Attributes = { readonly [K in (typeof ATTRIBUTES)[number]]?: string };
export type Child = Node | string | null;

export function element<K extends keyof HTMLElementTagNameMap>(tag: K, attributes: Attributes, ...children: readonly Child[]): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  for (const name of ATTRIBUTES) {
    const value = attributes[name];
    if (value !== undefined) node.setAttribute(name, value);
  }
  for (const child of children) if (child !== null) node.append(typeof child === "string" ? document.createTextNode(child) : child);
  return node;
}

/** A link to a route of this page or to a relative file; any other target is shown as text. */
export function link(target: string, attributes: Attributes, ...children: readonly Child[]): HTMLElement {
  if (!ROUTE.test(target) && !RELATIVE_FILE.test(target)) return element("span", attributes, ...children, ` (${target})`);
  const node = element("a", attributes, ...children);
  node.setAttribute("href", target);
  return node;
}

export function draw(mark: Mark): SVGElement {
  const node = document.createElementNS("http://www.w3.org/2000/svg", mark.tag);
  for (const [name, value] of Object.entries(mark.attributes)) if (DRAWING.includes(name)) node.setAttribute(name, String(value));
  if (mark.text !== undefined) node.textContent = mark.text;
  for (const child of mark.children ?? []) node.append(draw(child));
  return node;
}
