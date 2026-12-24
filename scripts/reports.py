"""Text of the terminal reports (docs/contracts/cli.md). A report selects and lays out values that a validated document, a run record or a definition file already holds. It computes none."""
from terminal import clean, table

DRAFT = "Labels in parentheses are draft wording and wait for review.\n"


class Words:
    """The shared vocabulary: the technical value first and its plain label after it."""

    def __init__(self, axes):
        self.axes, self.draft = axes, False

    def __call__(self, axis, value):
        entry = self.axes.get(axis, {}).get(value)
        if entry is None or entry["plain"] == value:
            return str(value)
        self.draft |= entry["review"] == "draft"
        return f"{value} ({entry['plain']})"


def lines(*items, indent="  "):
    return "".join(f"{indent}{clean(item)}\n" for item in items)


def labelled(rows, indent="  "):
    """`name  value` lines with aligned values."""
    width = max(len(clean(name)) for name, _ in rows)
    return "".join(f"{indent}{clean(name).ljust(width)}  {clean(value)}\n" for name, value in rows)


def capsule_report(document, pair=None, measure=None):
    """The report of a view model document, or the part of it about one stored pair or one measure."""
    say, sources, check = Words(document["vocabulary"]), document["sources"], document["check"]
    name = {run["run_id"]: run["configuration"] for run in document["runs"]}
    capsule, then, now = sources["capsule"], sources["register_at_capsule_time"], sources["register_current"]
    out = [f"Capsule {clean(capsule['name'])}/{clean(capsule['capsule_id'])}\n\nEvidence\n", labelled([
        ("integrity", f"{say('capsule_status', check['status'])}, format {capsule['format_version']}, manifest sha256 {capsule['manifest_sha256']}"),
        *((f"native evidence of {row['run_id']}", say("native_verification", row["state"])) for row in check["native_verification"]),
        ("author's notes", say("documentation", document["annotations"]["documentation"])),
        ("register at capsule time", f"version {then['version']}, sha256 {then['sha256']}"),
        ("current register", f"version {now['version']}, sha256 {now['sha256']}, " + ("which differs" if now["differs_from_capsule_time"] else "the same")),
        *(("left out here", f"{item['section']}: {item['reason']}") for item in document["omitted"])])]
    for key in ("intent", "findings"):
        if document["annotations"][key]:
            out.append(labelled([(f"author's {key}", document["annotations"][key])]))
    if not pair and not measure:
        out += ["\nRuns\n", table(["run", "configuration", "changed settings", "simulator revision", "evidence"], [[run["run_id"], run["configuration"], ", ".join(f"{item['label']['name']} = {item['display']['primary']}" for item in run["settings"]) or "none", run["simulator_revision"], say("evidence_status", run["evidence_status"])] for run in document["runs"]], "  ")]
    for item in document["comparisons"] if not measure else ():
        if pair not in (None, item["id"]):
            continue
        out += [f"\nPair {clean(item['configuration_a'])} and {clean(item['configuration_b'])} ({clean(item['id'])})\n", lines("declared change: " + (", ".join(item["intervention"]) or "none")),
                table(["contract field", "basis", "assessment", "note"], [[say("contract_field", row["field"]), say("basis", row["basis"]), say("assessment", row["assessment"]), row["note"]] for row in item["fields"]], "  ")]
        for level in ("controlled", "exploratory"):
            rows = [row for row in item["validity"] if row["claim_level"] == level]
            if rows:
                out += [f"  Measures that are {clean(say('claim_level', level))}\n", lines(*(say("measure", row["measure"]) + (f" {row['name'][len(row['measure']):]}" if row["name"] != row["measure"] else "") + (f"; blocking: {', '.join(block['field'] + ' ' + block['assessment'] for block in row['blocking'])}" if row["blocking"] else "") + (f"; declared by the author: {', '.join(row['declared'])}" if row["declared"] else "") + "".join(f"; {text}" for text in row["other_reasons"]) for row in rows), indent="    ")]
        for title, side in (("Input programs", item["inputs"]), ("Completed work", item["completed_work"]), ("Accepted requests", item["accepted_requests"])):
            out.append(f"  {title}: {clean(say('equality', side['equality']))}" + (f", {clean(side['meaning'])}" if side["meaning"] else "") + "\n")
            if pair:
                out.append(table(["name", item["configuration_a"], item["configuration_b"]], [[row["name"], row["a"], row["b"]] for row in side["rows"]], "    ") if side["rows"] else "")
    for item in document["measures"] if not pair else ():
        if measure not in (None, item["output_key"]):
            continue
        out += [f"\nMeasure {clean(say('output', item['output_key']))}\n", lines(f"population {say('population', item['population'])}; window {say('window', item['window'])}; definition {item['definition']['name']} {item['definition']['version']}")]
        if item["parameters"]:
            out.append(lines("parameters: " + ", ".join(f"{part['name']} = {part['value'] if part['value'] is not None else 'none'}" for part in item["parameters"])))
        heads = list(dict.fromkeys(quantity["label"]["name"] for row in item["per_run"] for quantity in row["quantities"]))
        cell = lambda quantity: "" if quantity is None else f"{quantity['display']['primary']}" + (f", {quantity['display']['secondary']}" if quantity["display"]["secondary"] else "") if quantity["display"]["primary"] is not None else quantity["status"]
        rows = []
        for row in item["per_run"]:
            own = {quantity["label"]["name"]: quantity for quantity in row["quantities"]}
            rows.append([row["configuration"], say("status", row["status"]), *(cell(own.get(head)) for head in heads)])
        out.append(table(["configuration", "status", *heads], rows, "  "))
        for row in item["per_run"]:
            if row["reason"]:
                out.append(lines(f"{row['configuration']}: {say('reason_class', row['reason']['reason_class'])}: {row['reason']['text']}"))
            if row["records"] and measure:
                out += [f"  Records of {clean(row['configuration'])}\n", table([column["name"] for column in row["records"]["columns"]], row["records"]["rows"], "    ")]
            elif row["records"]:
                out.append(lines(f"{row['configuration']}: stored records are shown with --measure {item['output_key']}"))
        out.append(lines(*(f"{claim['comparison']}: {say('claim_level', claim['claim_level'])}" for claim in item["validity"])) if measure else "")
    if not measure and not pair:
        rest = [row for row in document["outputs"] if not row["detail"]]
        out += ["\nOther stored outputs\n", table(["output", "configuration", "status", "reason"], [[row["output_key"], name[row["run_id"]], say("status", row["status"]), f"{say('reason_class', row['reason']['reason_class'])}: {row['reason']['text']}" if row["reason"] else ""] for row in rest], "  ")] if rest else []
        out += ["\nCoverage\n", lines(*(item["statement"] for item in document["coverage"]["pairs"]))]
    out += ["\nLimitations\n"]
    for item in document["statements"]:
        if not pair or set(item["runs"]) <= set(pair.split(":")):
            out.append(lines(f"{' and '.join(name[run] for run in item['runs'])}: {item['text']}"))
    out += ["".join(f"  {clean(line)}\n" for line in check["limitations"])]
    view = f" --pair {pair}" if pair else f" --measure {measure}" if measure else ""
    out.append(("\n" + DRAFT if say.draft else "") + f"\nThe same view as a page: dramdpnd open capsule {capsule['name']}/{capsule['capsule_id']}{view}\n")
    return "".join(out)


def run_report(data, axes):
    say = Words(axes)
    experiment = data["experiment"] or {}
    rows = [("run", data["run_id"]), ("artifact", data["artifact"]), ("experiment", experiment.get("name") or "none recorded"), ("configuration", experiment.get("configuration") or data["configuration_file"] or "none recorded"),
            ("source", f"{data['source_repository'] or 'not recorded'} @ {data['source_revision'] or 'not recorded'}"), ("evidence", say("evidence_status", data["evidence_status"])), ("execution", data["execution_status"]),
            ("exit code", "not recorded" if data["exit_code"] is None else data["exit_code"]), ("duration", "not recorded" if data["wall_seconds"] is None else f"{data['wall_seconds']} s"), ("started", data["started_at"] or "not recorded")]
    out = labelled(rows, "")
    if data["issues"]:
        out += "Evidence issues\n" + lines(*data["issues"])
    if data["stderr"] is not None:
        out += "Last lines of stderr.txt\n" + (lines(*data["stderr"]) or "  the file is empty\n")
    return out + (DRAFT if say.draft else "")


def capsule_list(rows, checked):
    if not rows:
        return "No capsule on this machine.\n"
    out = []
    for name in dict.fromkeys(row["name"] for row in rows):
        own = [row for row in rows if row["name"] == name]
        out += [f"{clean(name)}\n", table(["capsule", "format", "created", "status"], [[row["capsule_id"], row["format_version"], row["created_at"], row["status"] or "not checked"] for row in own], "  ")]
        out += [lines(f"{row['capsule_id']}: {issue}") for row in own for issue in row["issues"]]
    return "".join(out) + ("" if checked else "None of these capsules was checked. `dramdpnd capsule list --check` checks them.\n")


def binding_text(binding):
    return f"{binding['value']} in {binding['experiment']} ({', '.join(binding['configurations'])}), {binding['tree']}; {binding['locator']}"


def rules_list(data):
    register = data["register"]
    bound = [[item["id"], item.get("unit"), item.get("rule"), len(item.get("binding", [])) and "; ".join(str(binding["value"]) + " for " + ", ".join(binding["configurations"]) for binding in item["binding"]) or "no binding"] for item in data["parameters"]]
    return "".join([f"Rule register {clean(register['file'])}, version {register['version']}, sha256 {register['sha256']}\n", "Verification: " + ", ".join(f"{name} {count}" for name, count in data["verification"].items()) + "\n\nRules\n", table(["rule", "version", "defined by", "verification"], [[row["rule"], row["version"], row["defined_by"], row["verification"]] for row in data["rules"]], "  "),
                    "\nSources\n", table(["source", "kind", "title", "revision"], [[item["id"], item.get("kind"), item.get("title"), item.get("revision")] for item in data["sources"]], "  "), "\nParameters\n", table(["parameter", "unit", "rule", "bindings"], bound, "  ")])


def stored(value, indent="  "):
    """A register entry as it is stored: nested tables as indented blocks."""
    out = []
    for key, item in value.items():
        if isinstance(item, list) and item and all(isinstance(part, dict) for part in item):
            for part in item:
                out += [f"{indent}{clean(key)}\n", stored(part, indent + "  ")]
        else:
            out.append(f"{indent}{clean(key)}: {', '.join(clean(part) for part in item) if isinstance(item, list) else clean(item)}\n")
    return "".join(out)


def rule_report(data):
    out = f"Rule {clean(data['rule']['id'])}\n" + stored({key: value for key, value in data["rule"].items() if key != "id"})
    for item in data["parameters"]:
        out += f"Parameter {clean(item['id'])}\n" + stored({key: value for key, value in item.items() if key not in ("id", "binding")}) + (lines(*("binding: " + binding_text(binding) for binding in item["binding"])) if item.get("binding") else "  no binding\n")
    return out


def glossary_report(data):
    out = []
    for item in data["terms"]:
        rules = ", ".join(f"{rule['rule']} {rule['verification']}" for rule in item["rules"])
        out.append(f"{clean(item['id'])}: {clean(item['technical'])}" + (f" ({clean(item['plain'])})" if item["plain"] != item["technical"] else "") + "\n" + lines(item["definition"], *([f"rules: {rules}"] if rules else []), f"review: {item['review']}"))
    return "\n".join(out)


def experiment_list(data):
    out = table(["experiment", "artifact", "configurations", "description"], [[row[key] for key in ("experiment", "artifact", "configurations", "description")] for row in data["experiments"]]) if data["experiments"] else "No experiment definition under experiments/.\n"
    return out + "".join(f"left out {clean(name)}: {clean(why)}\n" for name, why in data["excluded"].items())


def experiment_report(data):
    out = [f"Experiment {clean(data['experiment'])}\n", labelled([("artifact", data["artifact"]), ("description", data["description"] or "none"), ("workloads", ", ".join(data["workloads"])), ("workload directory", data["workload_dir"]), ("generator", data["generator"]), ("time limit", f"{data['timeout_seconds']} s")]), "Configurations\n", lines(*data["configurations"]),
           "Configuration values that differ\n"]
    for row in data["differences"]:
        out += [f"  {clean(row['key'])}\n"]
        by_value = {}
        for name, value in row["values"].items():
            by_value.setdefault("absent" if value is None else value, []).append(name)
        out += [lines(*(f"{value}: {', '.join(names)}" for value, names in by_value.items()), indent="    ")]
        named = list(dict.fromkeys((item["parameter"], item["rule"], item["verification"], item["locator"]) for item in row["bindings"]))
        out += [lines(*(f"named by the register's binding of {parameter}: rule {rule}, verification {verification}; locator {locator}" for parameter, rule, verification, locator in named), indent="    ") if named else "    no register binding names this key\n"]
        several = [name for name in row["values"] if sum(item["configuration"] == name for item in row["bindings"]) > 1]
        out += [lines(f"more than one binding names this key for {', '.join(several)}", indent="    ")] if several else []
    return "".join(out) + "The definition does not say which difference is the intended one.\n"


def experiment_check(data):
    state = "valid" if data["valid"] else "not valid"
    out = f"Definition {clean(data['experiment'])}: {state}\n" + lines(*data["problems"])
    if data["missing_workloads"]:
        out += f"Workloads that are not there: {', '.join(map(clean, data['missing_workloads']))}\n  {clean(data['generator'] or 'no generator')} makes them.\n"
    return out


def evaluation_report(data):
    out = []
    for item in data["evaluations"]:
        capsule, native = item["capsule"], item["capsule"]["native_verification"]
        outcome = f"residual {item['residual']['residual']} ({item['residual']['status']})" if "residual" in item else f"{item['verdict']}: {item['reason']}"
        out.append(labelled([("Evidence", f"capsule {data['capsule']} {capsule['status']}"), ("", "native verification: " + (", ".join(f"{run} {state}" for run, state in native.items()) or "not reached")), ("", f"author's notes: {capsule['documentation']}"),
                             ("Record", f"{item['record']} version {item['record_version']}, registration {item['registration']}"), ("", f"class: {item.get('expectation_class') or 'not reached'}"),
                             ("Result", outcome), ("", f"claim level: {item['claim_level']}; tier: {item['tier']}"), *(("", text) for text in item["detail"] + item["registration_notes"] + item["limitations"] + item.get("class_reasons", [])), ("Stored", item["stored_as"])], ""))
    return "\n".join(out)
