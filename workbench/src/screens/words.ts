// Labels, shapes and small text helpers shared by the screens. Every label comes from the document's vocabulary.
import { element } from "../dom/element.ts";
import { assertNever } from "../model/types.ts";
import type { Assessment, ClaimLevel, Entry, NativeVerification, Quantity, Reason, RendererState, Review, Status, ViewModel } from "../model/types.ts";

type Shape = "yes" | "no" | "open" | "none" | "note";

export function word(document: ViewModel, axis: string, value: string): Entry {
  const entries = Object.hasOwn(document.vocabulary, axis) ? document.vocabulary[axis] : undefined;
  const entry = entries !== undefined && Object.hasOwn(entries, value) ? entries[value] : undefined;
  return entry ?? { technical: value, plain: value, explanation: "", review: "reviewed" };
}

function tag(shape: Shape, label: string): HTMLElement {
  return element("span", { class: `tag tag-${shape}` }, label);
}

export function statusTag(document: ViewModel, value: Status): HTMLElement {
  const shape = (): Shape => {
    switch (value) {
      case "observed": return "yes";
      case "not_observed": return "none";
      case "inconclusive": return "open";
      case "not_modeled": return "none";
      default: return assertNever(value);
    }
  };
  return tag(shape(), word(document, "status", value).plain);
}

export function assessmentTag(document: ViewModel, value: Assessment): HTMLElement {
  const shape = (): Shape => {
    switch (value) {
      case "satisfied": return "yes";
      case "violated": return "no";
      case "inconclusive": return "open";
      case "not_applicable": return "none";
      default: return assertNever(value);
    }
  };
  return tag(shape(), word(document, "assessment", value).plain);
}

export function claimTag(document: ViewModel, value: ClaimLevel): HTMLElement {
  const shape = (): Shape => {
    switch (value) {
      case "controlled": return "yes";
      case "exploratory": return "open";
      default: return assertNever(value);
    }
  };
  return tag(shape(), word(document, "claim_level", value).plain);
}

export function verificationTag(document: ViewModel, value: NativeVerification): HTMLElement {
  const shape = (): Shape => {
    switch (value) {
      case "verified": return "yes";
      case "unavailable": return "none";
      default: return assertNever(value);
    }
  };
  return tag(shape(), word(document, "native_verification", value).plain);
}

export function rendererTag(document: ViewModel, value: RendererState): HTMLElement {
  const shape = (): Shape => {
    switch (value) {
      case "current": return "yes";
      case "stale": return "note";
      default: return assertNever(value);
    }
  };
  return tag(shape(), word(document, "renderer_state", value).plain);
}

export function draftMark(review: Review): HTMLElement | null {
  switch (review) {
    case "draft": return element("span", { class: "draft" }, "draft wording");
    case "reviewed": return null;
    default: return assertNever(review);
  }
}

export function code(text: string): HTMLElement {
  return element("code", {}, text);
}

export function small(text: string): HTMLElement {
  return element("span", { class: "small" }, text);
}

/** An ISO 8601 time as "date time zone", by text alone so that it never depends on the reader's locale. */
export function time(iso: string): string {
  const parts = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.\d+)?(Z|[+-]\d{2}:\d{2})$/.exec(iso);
  return parts === null ? iso : `${parts[1]} ${parts[2]} ${parts[3] === "+00:00" || parts[3] === "Z" ? "UTC" : `UTC${parts[3]}`}`;
}

export function configuration(document: ViewModel, runId: string): string {
  return document.runs.find((run) => run.run_id === runId)?.configuration ?? runId;
}

export function reasonText(document: ViewModel, reason: Reason): HTMLElement {
  return element("span", { class: "reason" }, `${word(document, "reason_class", reason.reason_class).plain}: `, reason.engine_recorded ? element("q", {}, reason.text) : reason.text);
}

/** A setting as its number with the unit below it, since the label already names what was set. */
export function setting(document: ViewModel, quantity: Quantity): HTMLElement {
  const { primary } = quantity.display;
  return primary === null ? statusTag(document, quantity.status) : element("span", {}, primary, quantity.unit === null ? null : small(word(document, "unit", quantity.unit).plain));
}

/** The value as the document displays it, or its status in words. */
export function value(document: ViewModel, quantity: Quantity): HTMLElement {
  const { primary, secondary, note } = quantity.display;
  if (primary === null) return element("span", { class: "value" }, statusTag(document, quantity.status));
  const unit = quantity.unit === null || quantity.unit === "cycle" ? "" : ` ${word(document, "unit", quantity.unit).plain}`;
  return element("span", { class: "value" }, element("span", {}, primary, unit), secondary === null ? null : small(secondary), note === null ? null : small("no nanosecond form"));
}
