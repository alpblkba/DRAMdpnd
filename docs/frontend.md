# Capsule pages

`dramdpnd open capsule NAME` checks a sealed [capsule](contracts/capsules.md), writes one offline HTML page about it and opens that page. Python reads the evidence and builds the [view model](contracts/view-model.md). The TypeScript renderer in `workbench/` draws the view model and computes no result of its own.

The Episodes view shows a few recovery episodes on a timeline beside their commands. They are [recomputed from native evidence](contracts/view-model.md#reconstructed-episodes) while the page is made and are labelled as not sealed. Each run is parsed again in its own process, which takes most of the time that `open` needs and up to about 1 GB of memory per run for the stored `e1-refs-sweep` capsule. A run whose native evidence is missing, or whose definitions changed, shows that state instead.

```bash
./bin/dramdpnd open capsule e1-refs-sweep
./bin/dramdpnd open capsule e1-refs-sweep --measure recovery_latency.derived_end
./bin/dramdpnd open capsule e1-refs-sweep --view evidence --print
```

A bare name is accepted when exactly one capsule under it has the current format and passes `capsule check`. The selected identity and the reason for every excluded candidate go to stderr. Otherwise the command ends with exit code 2 and asks for `NAME/CAPSULE_ID`. An explicitly named capsule that fails its check ends with exit code 1.

The page is `runs/workbench/capsules/CAPSULE_ID/index.html`, a generated and ignored file. Its address goes to stdout. `--print` stops there, and so does a run whose stdout is not a terminal or whose environment defines `CI`.

The page records the state of the evidence at the time it was made. A browser cannot read the evidence files, so the page cannot check them again. The run-level [workbench](workbench.md) made by `dramdpnd ui` is a separate page.

## Building the renderer

The committed bundle in `workbench/bundle/` is enough to make pages, so ordinary use needs no Node. Changing the renderer needs the Node major version in `workbench/.nvmrc`. TypeScript and esbuild are the only packages, pinned in `workbench/package-lock.json` together with their platform binaries.

```bash
cd workbench
npm ci --ignore-scripts
npm run check
npm run build
npm test
```

`npm run build` writes `renderer.js`, `renderer.css` and `provenance.json`. The provenance manifest holds the SHA-256 of every input and output, the tool versions and the build command. The bundle contains no time and no absolute path, so the same inputs and tools give the same bytes.

`open` compares the bundle with this manifest before it writes anything. An output that differs from its recorded hash is an integrity failure: exit code 1 and no page. A source that changed after the build makes the renderer stale: the page is written, stderr carries a warning and the page shows a notice.

## Checking the renderer

```bash
./scripts/check_release.py
./scripts/check_release.py --frontend
python3 scripts/check_frontend.py --screenshots DIRECTORY
```

The first command needs no Node. It compares the bundle with its manifest, which is a consistency check and not evidence that the sources produce the bundle, and it reports the frontend tests as `NOT_TESTED`.

`--frontend` reinstalls the packages, checks the types, rebuilds into a temporary directory, compares the bytes and runs the Node and browser tests. The reinstall needs the npm registry or a filled npm cache. A missing Node, Playwright or browser is a failure and never a skip. A renderer change is ready for release only after this command passes.

The browser tests use the project-local Playwright described in [development verification](development.md#recording-dependencies). `DRAMDPND_CHROMIUM` can name another Chromium executable (the older name `DRAMDPD_CHROMIUM` is still read), and the output states the version that ran. The check also needs the stored `e1-refs-sweep` capsule. Without it the synthetic documents are still tested, but the check fails, because the page of a real capsule and the render time were not tested. The third command runs the same steps and also writes a screenshot of every view in both themes.

## Engineering contract

| Requirement | Enforced by |
| --- | --- |
| The compiler runs with `strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes` and the other options in `workbench/tsconfig.json`. | `npm run check` |
| Sources contain no `any`, type assertion, non-null assertion or suppressed compiler error. | `sources.test.mjs` |
| Data enters as `unknown` and becomes typed only in `src/model/decode.ts`. The decoder checks structure and references; the generator judges scientific meaning. | `model.test.mjs`, `test_view_model.py` |
| Status vocabularies are unions of string literals, and a `switch` over one ends in `assertNever`. | `npm run check` |
| `null` means that no value exists and is never drawn as zero, an empty string or a default. | `charts.test.mjs`, `browser.mjs` |
| `model` imports nothing, `dom` and `charts` import `model`, `screens` import those three, `app` imports all of them, and only `main.ts` imports `app`. Sources are one directory deep. | `sources.test.mjs` |
| Renderer code names no mechanism and has no branch for a particular measure or configuration. | `sources.test.mjs`, the synthetic document in `browser.mjs` |
| Elements are created only in `src/dom/element.ts`, which sets text as text and accepts listed attributes. No markup, script, network or storage function appears in the sources or the bundle. | `sources.test.mjs` |
| Colours are defined only in `src/styles/tokens.css`. There are no inline styles, and every status has a word and a glyph. | `sources.test.mjs`, `browser.mjs` |
| Charts compute positions and ticks only. A statistic, unit conversion or status comes from the view model. | Review; `charts.test.mjs` and `timeline.test.mjs` cover positions |
| Text does not depend on the reader's locale or time zone. | `sources.test.mjs`, `browser.mjs` |
| `renderer.js` is at most 150 KB and `renderer.css` at most 30 KB. | `test_workbench_page.py` |
| The view model is at most 3 MB and the page at most 5 MB, episodes included, and the first render takes less than one second. | `browser.mjs`, for the stored capsule |

## Page safety

Text in a view model is untrusted, because authors write parts of it. The document is embedded as JSON with `<`, `>`, `&`, U+2028 and U+2029 escaped, and the renderer reads it with `JSON.parse`. The content security policy allows only the hash of the one inline script and the hash of the one inline style element, and it blocks every other source. The page requests nothing.

An address inside the page is resolved only against identifiers in the document, and any other address shows a not-found view that does not repeat it. A link target is a route the renderer built or a relative path the generator checked. Any other target is shown as text.

The browser tests compare documents that contain markup, handlers, quotes, line separators, direction overrides and a script address with otherwise equal documents that contain plain words. Both must give the same element tree, and the text must appear literally. The generator refuses absolute paths, the home directory, user and host names and private locations before a page is written.

## Accessibility

WCAG 2.2 AA is the target. The automated tests do not establish conformance or usability for new readers. These properties are tested:

- contrast of at least 4.5:1 for listed text pairs and 3:1 for listed graphic pairs, in both themes;
- one first-level heading, no skipped heading level, and one header, navigation, evidence and main landmark;
- a caption and scoped header cells for every table;
- a name and a table alternative for every chart;
- a button for every boundary of an episode, whose selection is also stated in words;
- keyboard access to every link, disclosure and scrolling region, with a visible focus outline;
- no animation, and no horizontal page overflow at widths of 390, 1280 and 1440 pixels.

Screen readers, zoom levels and browsers other than Chromium have not been tested.
