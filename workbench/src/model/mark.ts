// A drawing as data. Charts return it and the DOM helper turns it into elements, so that chart layout can be tested without a browser.
export interface Mark {
  tag: "svg" | "g" | "line" | "circle" | "path" | "rect" | "text" | "title";
  attributes: Readonly<Record<string, string | number>>;
  text?: string;
  children?: readonly Mark[];
}
