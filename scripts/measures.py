"""Common rules for measure results (docs/contracts/measures.md): status, ratios, exclusions, versions."""

import hashlib
import json

STATUSES = ("observed", "not_observed", "inconclusive", "not_modeled")
QUANTILE_RULE = "quantile q of n ascending values is the value at 0-based index min(n - 1, floor(q * n)); the median is q = 0.5, so for even n it is the upper of the two middle values"


def quantile(values, q):
    """QUANTILE_RULE on ascending values; the caller handles an empty population."""
    return values[min(len(values) - 1, int(q * len(values)))]


def distribution(values):
    """count, min, median, max and mean; an empty population gives None (JSON null), never 0."""
    values = sorted(values)
    if not values:
        return {"count": 0, "min": None, "median": None, "max": None, "mean": None}
    return {"count": len(values), "min": values[0], "median": quantile(values, 0.5), "max": values[-1], "mean": sum(values) / len(values)}


def shown(value, spec=""):
    """Text form of a statistic: `n/a` when it is unavailable, so an empty group never reads as 0."""
    return "n/a" if value is None else format(value, spec)


def spec_hash(spec):
    """Version hash of a measure specification; any change that can alter a value changes the hash."""
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


ROLES = ("input", "output")


def instance(name, spec, **parameters):
    """One definition instance: the specification with the parameters that change its value (G, W, boundary pair, scope, window). Different parameters give a different hash."""
    if spec.get("role") not in ROLES:
        raise ValueError(f"definition {name} declares no role")
    return {"definition": name, "version": spec["version"], "role": spec["role"], "parameters": dict(sorted(parameters.items())), "hash": spec_hash({"definition": spec, "parameters": parameters})}


def ratio(numerator, denominator):
    """A ratio always carries its denominator; a zero denominator gives `undefined`, never 0 % or 100 %."""
    return {"value": numerator / denominator if denominator else "undefined", "numerator": numerator, "denominator": denominator}


def result(status, value=None, excluded=None, reason=None):
    """One measure result. `excluded` maps each exclusion rule to its count and is reported even when zero."""
    if status not in STATUSES:
        raise ValueError(f"unknown measure status: {status}")
    if excluded is None:
        raise ValueError("every result reports its excluded counts, even when there are none")
    if status in ("inconclusive", "not_modeled") and (value is not None or not reason):
        raise ValueError(f"a {status} result reports no value and states its reason")
    if status == "observed" and value is None:
        raise ValueError("an observed result reports its value")
    return {"status": status, "value": value, "excluded": dict(sorted(excluded.items())), "reason": reason}
