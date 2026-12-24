# Development verification

Run these checks from the repository root after changing execution, evidence processing, measurements, the workbench or its documentation:

```bash
./scripts/check_release.py
```

The offline check runs the whole test suite as `python3 -m unittest discover -s tests` runs it, with the event cache in a temporary directory and a final test that fails if `runs/event-cache/` changed. The Docker harness tests skip unless `--integration` sets `DRAMDPND_INTEGRATION=1`, since each of them writes a new run record. The check also runs CLI diagnostics, Markdown link checks, figure manifest checks, asset checks and ignore-boundary checks. It does not build simulators or require recording tools. Docker integration and demo regeneration are reported as `NOT_TESTED` unless requested.

With the local simulator and recording environments prepared, run:

```bash
./scripts/check_release.py --integration --demos
```

Integration executes one bounded ordinary workload per backend. Demo regeneration executes an additional WMB run and produces the terminal and browser GIFs. Check the affected measurements, inspect the workbench and recorded frames, and update the documentation before completing a development cycle. A skipped check is not a pass.

After changing the renderer in `workbench/`, also run:

```bash
./scripts/check_release.py --frontend
```

It rebuilds the renderer bundle, compares it with the committed bytes and runs the Node and browser tests. [Capsule pages](frontend.md) describes the build, the tests and the rules for renderer code.

## Test tiers

Every test belongs to one tier. A test that needs more than the repository and Python declares its tier with `needs` from `tests/test_tiers.py`, and the reason of a skipped test starts with the name of its tier. The release check prints one line per tier with the number of tests that were executed, passed, failed and skipped. A tier whose tests did not execute is `NOT_TESTED`, never `PASS`, and its line names what stays unverified.

| Tier | Needs | How to supply it |
| --- | --- | --- |
| `portable` | The repository and Python 3.11 or later | Nothing else |
| `evidence` | The recorded E1 runs, the stored `e1-refs-sweep` capsule and the transcripts in `runs/transcripts/` | These records are local and are not published. New runs of the same configurations have other identifiers and do not replace them |
| `docker` | The ARM64 workbench image and the built simulators | `check_release.py --integration` |
| `frontend` | Node and the locked packages in `workbench/` | `check_release.py --frontend` |
| `browser` | The project-local Playwright browser and the stored capsule | `check_release.py --frontend` |

A fresh clone therefore verifies the portable tier: the contracts, the analyses and the command line on invented evidence. It does not verify any recorded run, the binding of a page to a stored capsule, a simulator or the behaviour of a page in a browser. One tier runs alone with:

```bash
python3 scripts/run_tests.py --tier portable
```

On a machine that holds the recorded runs and the stored capsule, this command runs everything that `--frontend` runs and also fails when a test of the evidence or browser tier is skipped:

```bash
python3 scripts/check_release.py --maintainer
```

### Command line transcripts

`tests/fixtures/cli/*.json` records what the command line prints and writes for invented runs. The replay runs each command in a temporary workspace with stand-ins for Git, Docker, the simulators and the browser, and compares the bytes, the exit code and the files. A recorded result is never edited. A change made on purpose is listed in `tests/fixtures/cli/migrations.json` with the result that replaces it. The recorder below fills in the cases without a `result` and makes the results of the declared migrations again, since every new command changes the help text. The old results stay as they are:

```bash
python3 tests/test_cli_transcripts.py --record
```

### Command model and generated references

`scripts/cli_model.py` describes every command. After a change there, write `docs/cli.md` and `docs/dramdpnd.1` again and record the changed help texts. The release check fails while either reference is stale.

```bash
python3 scripts/cli_reference.py
python3 tests/test_cli_transcripts.py --record
```

## Recording dependencies

The tested host uses VHS 0.12.1, ttyd 1.7.7-unknown, FFmpeg 9.0.2, Node 26.3.0 and Playwright 1.64.0, with cached Chromium revision 1248 and Playwright FFmpeg revision 1013. A fresh Playwright installation has not been verified end to end. These dependencies are only needed for recording, not ordinary simulation or offline tests.

On macOS, install VHS using the [upstream instructions](https://github.com/charmbracelet/vhs#installation). Ensure ttyd, FFmpeg, ffprobe, Python 3 and Node are available. Install the [plotting environment](figures.md) and the project-local browser recorder:

```bash
brew install vhs
npm install --prefix .venv/playwright playwright@1.64.0 --no-audit --no-fund --ignore-scripts
./.venv/playwright/node_modules/.bin/playwright install chromium
```

The Playwright package stays under ignored `.venv/`. The recording script needs a working WMB backend, a validated QPRAC run and a validated upstream RAM2BIN trace with a built RamViz viewer. Generate the missing runs first using the corresponding simulator commands.

## Regenerating the demonstrations

```bash
./scripts/render_demos.sh
```

The terminal tapes in `demos/` use a fixed Bash prompt and relative paths. The first runs `doctor`, `wmb --relative` and `runs`; the second runs `verify`, `analyze --summary`, `figures` and `ui --no-open` for the newly validated WMB run.

`scripts/record_browser_demos.cjs` uses headless Chromium to navigate the actual workbench and RamViz. It records WMB and QPRAC run selection, observations and measurement definitions, then opens a genuine RAM2BIN trace. FFmpeg converts the 1440 × 900 recordings to GIF; the workbench GIF is scaled to 1360 × 850. The recorder omits the workbench execution-command panel because it may contain private mount paths. The temporary RamViz access token stays inside the recorder process.

The renderer checks all four staged GIFs before replacing the public files in `docs/assets/`. A recording or validation failure preserves the previous assets. Inspect the resulting GIFs for readable text, unintended private information and accurate interaction. The older `workbench.png` remains a separate historical capture. Run regeneration after relevant development changes, not during ordinary experiments.
