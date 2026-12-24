"""Load and check the rule register (docs/contracts/rules.md).

The reverse index of rule citations is computed on every call and never stored.
"""
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTER = ROOT / "rules" / "prac.toml"
DEFINED_BY = {"jedec", "mechanism_paper", "controller_policy", "experiment", "analysis", "first_principles"}
VERIFICATION = {"verified", "derived", "pending", "not_in_source", "conflicting"}
RELATION = {"conforms", "differs", "unknown"}
PROVENANCE = {"config_derived", "pinned_source", "run_output", "normative_specification"}
SOURCE_KIND = {"jedec_standard", "paper", "simulator_tree", "analysis_code"}
GAP = ("to confirm", "to record")
# Source kinds a statement of each defined_by class may be verified against; a jedec rule is never verified against a simulator or analysis source.
VERIFIABLE_FROM = {"jedec": {"jedec_standard"}, "mechanism_paper": {"paper"}, "controller_policy": {"simulator_tree"}, "experiment": {"analysis_code", "simulator_tree"}, "analysis": {"analysis_code"}, "first_principles": set()}
CITATION = re.compile(r"rule:([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)")
TIMINGS = ("tRP", "tRFC", "tREFI", "tRFM")


def load(path=REGISTER):
    with open(path, "rb") as source:
        return tomllib.load(source)


def known(locator):
    return isinstance(locator, str) and locator.strip() != "" and not any(gap in locator for gap in GAP)


def citations(paths):
    """{rule id: ["file:line", ...]} over the given files, computed on every call."""
    index = {}
    for path in paths:
        for number, line in enumerate(Path(path).read_text().splitlines(), 1):
            for match in CITATION.finditer(line):
                index.setdefault(match.group(1), []).append(f"{Path(path).relative_to(ROOT) if Path(path).is_relative_to(ROOT) else path}:{number}")
    return index


def cited_files(root=ROOT):
    return sorted((root / "docs/contracts").glob("*.md")) + sorted(path for path in (root / "scripts").glob("*.py") if path.name != "rules.py")


def check(register, files=(), e1=None):
    """Problems in the register, its citations and its E1 timing bindings; an empty list means the register passes."""
    problems = []
    sources = {item.get("id"): item for item in register.get("source", [])}
    rules = {item.get("id"): item for item in register.get("rule", [])}
    parameters = {item.get("id") for item in register.get("parameter", [])}
    for kind, items in (("source", register.get("source", [])), ("rule", register.get("rule", [])), ("parameter", register.get("parameter", []))):
        seen = set()
        for item in items:
            if item.get("id") in seen:
                problems.append(f"{kind} {item.get('id')}: duplicate id")
            seen.add(item.get("id"))
    for item in register.get("source", []):
        if item.get("kind") not in SOURCE_KIND:
            problems.append(f"source {item.get('id')}: kind {item.get('kind')!r} is not in the vocabulary")
    for rule in register.get("rule", []):
        name = rule.get("id")
        if type(rule.get("version")) is not int:
            problems.append(f"rule {name}: version must be an integer")
        if rule.get("defined_by") not in DEFINED_BY:
            problems.append(f"rule {name}: defined_by {rule.get('defined_by')!r} is not in the vocabulary")
        state = rule.get("verification")
        if state not in VERIFICATION:
            problems.append(f"rule {name}: verification {state!r} is not in the vocabulary")
        if state == "verified":
            against = rule.get("verified_against") if isinstance(rule.get("verified_against"), list) else []
            if not against or not any(known(item.get("locator")) for item in rule.get("primary", [])):
                problems.append(f"rule {name}: verified needs verified_against and a primary locator without a gap")
            for source in against:
                if source not in sources:
                    problems.append(f"rule {name}: verified_against {source!r} is not a registered source")
                elif not known(sources[source].get("revision")):
                    problems.append(f"rule {name}: verified_against {source} has no identified revision")
                elif sources[source].get("kind") not in VERIFIABLE_FROM.get(rule.get("defined_by"), set()):
                    problems.append(f"rule {name}: a {rule.get('defined_by')} rule cannot be verified against {sources[source].get('kind')} source {source}")
            for item in rule.get("primary", []):
                if item.get("source") not in against:
                    problems.append(f"rule {name}: primary source {item.get('source')!r} is not in verified_against")
        if state == "derived" and (rule.get("defined_by") not in ("first_principles", "analysis") or not rule.get("assumptions")):
            problems.append(f"rule {name}: derived needs defined_by first_principles or analysis and a nonempty assumptions list")
        for item in rule.get("primary", []) + rule.get("secondary", []):
            if item.get("source") not in sources:
                problems.append(f"rule {name}: source {item.get('source')!r} is not registered")
        for parameter in rule.get("parameters", []):
            if parameter not in parameters:
                problems.append(f"rule {name}: parameter {parameter!r} is not a registered parameter")
        for dependency in rule.get("depends_on", []):
            if dependency == name or dependency not in rules:
                problems.append(f"rule {name}: depends_on {dependency!r} is not another registered rule")
        for item in rule.get("implementation", []):
            if item.get("tree") not in sources:
                problems.append(f"rule {name}: implementation tree {item.get('tree')!r} is not registered")
            if item.get("relation") not in RELATION:
                problems.append(f"rule {name}: relation {item.get('relation')!r} is not in the vocabulary")
            elif state == "pending" and item["relation"] != "unknown":
                problems.append(f"rule {name}: an implementation of a pending rule has relation unknown, not {item['relation']}")
    problems.extend(cycles(rules))
    for parameter in register.get("parameter", []):
        name = parameter.get("id")
        if "rule" in parameter and parameter["rule"] not in rules:
            problems.append(f"parameter {name}: rule {parameter['rule']} is not registered")
        if not parameter.get("unit"):
            problems.append(f"parameter {name}: unit is missing")
        rule = rules.get(parameter.get("rule")) or {}
        clauses = {item.get("locator") for item in rule.get("primary", []) if (sources.get(item.get("source")) or {}).get("kind") == "jedec_standard" and known(item.get("locator"))}
        if ("normative_value" in parameter or any("normative_specification" in (b.get("provenance") or []) for b in parameter.get("binding", []))) and (
                rule.get("defined_by") != "jedec" or rule.get("verification") != "verified" or parameter.get("normative_locator") not in clauses):
            problems.append(f"parameter {name}: normative content needs a verified jedec rule and a normative_locator that is one of its clause locators")
        claimed = set()
        for binding in parameter.get("binding", []):
            if binding.get("tree") not in sources:
                problems.append(f"parameter {name}: binding tree {binding.get('tree')!r} is not registered")
            elif not known(sources[binding["tree"]].get("revision")):
                problems.append(f"parameter {name}: binding tree {binding['tree']} has no identified revision")
            if not binding.get("configurations") or not binding.get("provenance") or set(binding["provenance"]) - PROVENANCE:
                problems.append(f"parameter {name}: a binding names its configurations and provenance classes from the vocabulary")
            if not binding.get("experiment") or type(binding.get("value")) not in (int, float):
                problems.append(f"parameter {name}: a binding names its experiment and a numeric value")
            for configuration in binding.get("configurations") or []:
                key = (binding.get("tree"), binding.get("experiment"), configuration)
                if key in claimed:
                    problems.append(f"parameter {name}: {configuration} of {key[1]} on {key[0]} has more than one binding")
                claimed.add(key)
    for rule, places in citations(files).items():
        if rule not in rules:
            problems.extend(f"{place}: rule:{rule} is not registered" for place in places)
    if e1 is not None:
        problems.extend(drift(register, e1))
    return problems


def bindings(register, experiment, configuration, revision=None):
    """(parameter, binding) for every binding of an experiment's configuration; with a revision, only those of the source tree it names."""
    for parameter in register.get("parameter", []):
        for binding in parameter.get("binding", []):
            tree = binding.get("tree", "").partition("@")[2]
            if binding.get("experiment") == experiment and configuration in binding.get("configurations", []) and (revision is None or tree and revision.startswith(tree)):
                yield parameter, binding


def cycles(rules):
    """A problem for every rule that reaches itself through depends_on."""
    out = []
    for start in rules:
        stack, seen = list(rules[start].get("depends_on", [])), set()
        while stack:
            current = stack.pop()
            if current == start:
                out.append(f"rule {start}: depends_on forms a cycle")
                break
            if current in rules and current not in seen:
                seen.add(current)
                stack.extend(rules[current].get("depends_on", []))
    return out


def drift(register, e1):
    """Compare each E1 configuration's timing derived by episodes.py with the register binding for that configuration."""
    import episodes
    from compare import flatten_yaml
    out = []
    bound = {}
    for p in register.get("parameter", []):
        for b in p.get("binding", []):
            if b.get("experiment") == "e1":
                for config in b.get("configurations") or []:
                    bound.setdefault((p["id"], config), set()).add(b.get("value"))
    for path in sorted(Path(e1).glob("*.yaml")):
        derived = episodes.timing(flatten_yaml(path.read_text()))
        if "not_modeled" in derived:
            out.append(f"drift: {path.stem}: episodes.py derives no timing ({derived['not_modeled']})")
            continue
        values = {name: derived[name]["cycles"] for name in TIMINGS} | {"tCK": derived["tRFC"]["inputs"]["tCK_ps"]}
        for name, value in values.items():
            values_bound = bound.get((name, path.stem), set())
            if not values_bound:
                out.append(f"drift: {name} for {path.stem} has no register binding (episodes.py derives {value})")
            elif len(values_bound) > 1:
                out.append(f"drift: {name} for {path.stem} has conflicting register bindings {sorted(values_bound)}")
            elif values_bound != {value}:
                out.append(f"drift: {name} for {path.stem}: register {next(iter(values_bound))}, episodes.py {value}")
    return out


def pending(register, files=()):
    """Pending rules with every place that cites them."""
    index = citations(files)
    return [(rule["id"], rule["defined_by"], index.get(rule["id"], [])) for rule in register.get("rule", []) if rule.get("verification") == "pending"]
