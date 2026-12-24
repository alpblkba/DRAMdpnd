"""Check the renderer bundle and assemble the offline page of a capsule (docs/frontend.md)."""
import base64
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import quote

import capsule
import evidence
import view_model

ROOT = Path(__file__).resolve().parents[1]
WORKBENCH = ROOT / "workbench"
BUNDLE = ("renderer.js", "renderer.css")
BUILD_FILES = (".nvmrc", "build.mjs", "package-lock.json", "package.json", "tsconfig.json")


def bundle_problems(directory=WORKBENCH):
    """Two lists: where the bundle differs from its own provenance manifest, and where the sources changed since it was built. This is a consistency check and says nothing about who made either."""
    directory = Path(directory)
    try:
        record = json.loads((directory / "bundle/provenance.json").read_text())
        outputs, inputs = dict(record["outputs"]), dict(record["inputs"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        return [f"provenance.json is unreadable ({type(error).__name__})"], []
    integrity = [f"{name} differs from the hash recorded when it was built" for name in BUNDLE if not (directory / "bundle" / name).is_file() or evidence.sha256(directory / "bundle" / name) != outputs.get(name)]
    present = {name: evidence.sha256(directory / name) for name in BUILD_FILES if (directory / name).is_file()}
    present |= {path.relative_to(directory).as_posix(): evidence.sha256(path) for path in (directory / "src").rglob("*") if path.suffix in (".ts", ".css")}
    stale = [f"{name} {'was added' if name not in inputs else 'was removed' if name not in present else 'changed'} after the bundle was built" for name in sorted(present | inputs) if present.get(name) != inputs.get(name)]
    return integrity, stale


class PageError(evidence.EvidenceError):
    """A page that is not made; `code` is the exit code of the command."""
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def embedded(document):
    """The document as JSON that no HTML parser can end early or read as markup."""
    text = json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    for character in "<>&\u2028\u2029":
        text = text.replace(character, f"\\u{ord(character):04x}")
    return text


def source_hash(text):
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def renderer_source(directory=WORKBENCH):
    """The renderer's identity for the document's sources; raises when the bundle differs from its manifest."""
    integrity, stale = bundle_problems(directory)
    if integrity:
        raise PageError("the renderer bundle does not match its provenance manifest: " + "; ".join(integrity))
    script, styles = (evidence.sha256(Path(directory) / "bundle" / name) for name in BUNDLE)
    return {"origin": "presentation_content", "sha256": script, "css_sha256": styles, "state": "stale" if stale else "current"}, stale


def assemble(document, directory=WORKBENCH):
    """One self-contained page: the document as inert JSON, the bundle inline and a policy that allows exactly these two texts and no request."""
    script, styles = ((Path(directory) / "bundle" / name).read_text() for name in BUNDLE)
    if "</script" in script.lower() or "<!--" in script or "</style" in styles.lower():
        raise PageError("the renderer bundle contains text that would end its element")
    policy = f"default-src 'none'; script-src {source_hash(script)}; style-src {source_hash(styles)}; img-src data:; base-uri 'none'; form-action 'none'"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DRAMdpnd</title>
<style>{styles}</style>
</head>
<body>
<div id="app"><p>This page needs JavaScript. It loads nothing from the network.</p></div>
<script type="application/json" id="view-model">{embedded(document)}</script>
<script>{script}</script>
</body>
</html>
"""


def select(reference):
    """The capsule to show, its check and one line per candidate that was left out. An exact identity is taken as given; a name needs exactly one valid capsule of the current format."""
    if "/" in reference:
        folder = capsule.resolve(reference)
        result = capsule.check(folder)
        if result["status"] != "VALID":
            raise PageError(f"{reference} is {result['status']}: " + "; ".join(result["issues"]))
        return folder, result, []
    base = capsule.resolve(reference).parent
    checks = {folder: capsule.check(folder) for folder in sorted(base.iterdir()) if capsule.CAPSULE_ID.fullmatch(folder.name) and (folder / capsule.MANIFEST).is_file()}
    valid = [folder for folder, result in checks.items() if result["status"] == "VALID" and result["format_version"] == capsule.FORMAT_VERSION]
    excluded = [f"excluded {reference}/{folder.name}: {'; '.join(result['issues']) or result['status']}" for folder, result in checks.items() if folder not in valid]
    if len(valid) != 1:
        raise PageError("\n".join([f"{len(valid)} valid capsules under {reference}; name one as NAME/CAPSULE_ID", *(f"candidate {reference}/{folder.name}" for folder in valid), *excluded]), 2)
    return valid[0], checks[valid[0]], excluded


def route(document, view=None, pair=None, measure=None):
    """The address of a view inside the page; a pair or measure that the document does not hold is refused."""
    view = view or ("comparison" if pair else "measure" if measure else "overview")
    if (pair and view != "comparison") or (measure and view != "measure"):
        raise PageError("--pair belongs to --view comparison and --measure to --view measure", 2)
    for item, known, name in ((pair, [entry["id"] for entry in document["comparisons"]], "pair"), (measure, [entry["output_key"] for entry in document["measures"]], "measure")):
        if item and item not in known:
            raise PageError(f"no {name} {item} in this capsule's page; it has {', '.join(known)}", 2)
    source = document["sources"]["capsule"]
    return "#/" + "/".join(quote(part, safe=":") for part in ("capsule", source["name"], source["capsule_id"], view, pair or measure) if part)


def write(folder, result, output=None, directory=WORKBENCH, **target):
    """Make the page of a checked capsule. Returns its path, the address of the requested view and the reasons the renderer is stale. Nothing is written unless the bundle, the document and the requested view are all sound."""
    output = Path(output) if output else ROOT / "runs/workbench/capsules" / Path(folder).name / "index.html"
    if any(path.is_symlink() for path in (output, *output.parents) if path.is_relative_to(ROOT) and path != ROOT):
        raise PageError("the page path must not contain a symbolic link")
    renderer, stale = renderer_source(directory)
    document = view_model.build(folder, check=result, renderer=renderer, page_directory=output.parent)
    return output, save(document, output, directory, **target), stale


def save(document, output, directory=WORKBENCH, **target):
    """Write the page of a document that is already checked and return the address of the requested view."""
    fragment = route(document, **target)
    text = assemble(document, directory)
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(output.name + ".partial")
    partial.write_text(text)
    os.replace(partial, output)
    return fragment
