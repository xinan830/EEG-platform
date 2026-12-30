"""Verify a complete channel-reference montage before selecting any subset."""

from collections.abc import Mapping, Sequence
from math import isclose


def _equal_weights(weights: object, count: int) -> bool:
    if weights is None:
        return True
    if not isinstance(weights, (tuple, list)):
        return False
    if not weights:
        return True
    if len(weights) != count or not count:
        return False
    return all(type(w) in (float, int) and 0 < w <= 1 and
               (w == 1 if count == 1 else isclose(w, 1 / count, rel_tol=1e-12)) for w in weights)


def common_channel_sites(formulas: Sequence[Mapping[str, object]] | None) -> dict[str, str]:
    """Return case-folded output -> physical positive only for a shared negative.

    A single pair or a selection cut from a bipolar chain is not evidence of
    a common reference. Never infer electrode identity from a suffix alone.
    """
    if not formulas or len(formulas) < 2:
        return {}
    sites: dict[str, str] = {}
    positives: set[str] = set()
    reference = None
    for row in formulas:
        if not isinstance(row, Mapping) or str(row.get("negative_kind")).casefold() != "channel":
            return {}
        negatives = row.get("negative_labels")
        if not isinstance(negatives, (tuple, list)) or len(negatives) != 1:
            return {}
        name, positive, negative = row.get("name"), row.get("positive"), negatives[0]
        if not all(isinstance(value, str) and value.strip() for value in (name, positive, negative)):
            return {}
        output = str(name).strip().casefold()
        site = str(positive).strip()
        ref = str(negative).strip().casefold()
        if (reference is not None and reference != ref) or ref == site.casefold():
            return {}
        if not _equal_weights(row.get("negative_weights"), 1):
            return {}
        if output != f"{site.casefold()}-{ref}" or site.casefold() in positives:
            return {}
        reference = ref
        sites[output] = site
        positives.add(site.casefold())
    return sites


def common_spatial_sites(
    formulas: Sequence[Mapping[str, object]], *, legacy_mean: bool = False, allow_pair: bool = False,
) -> dict[str, str]:
    """Validate the entire registered montage, not just the retained EEG subset."""
    if not isinstance(formulas, (list, tuple)) or not formulas or not isinstance(formulas[0], Mapping):
        return {}
    kind = str(formulas[0].get("negative_kind")).casefold()
    if kind == "channel":
        return common_channel_sites(formulas)
    if kind not in {"originalhardwarereference", "mean"} and not (allow_pair and kind == "specifiedpair"):
        return {}
    suffix = {"mean": "-avg", "originalhardwarereference": "-ref", "specifiedpair": "-pair"}[kind]
    # Older saved mean topomaps recorded the positive but omitted the pool.
    omitted_pool = legacy_mean and kind == "mean" and all(
        isinstance(row, Mapping) and "negative_labels" not in row for row in formulas
    )
    sites: dict[str, str] = {}
    seen: set[str] = set()
    reference = None
    for row in formulas:
        if not isinstance(row, Mapping) or str(row.get("negative_kind")).casefold() != kind:
            return {}
        name, positive = row.get("name"), row.get("positive")
        if not isinstance(name, str) or not isinstance(positive, str) or not positive.strip():
            return {}
        key, site = name.strip().casefold(), positive.strip().casefold()
        labels = row.get("negative_labels", ())
        if not isinstance(labels, (tuple, list)) or any(not isinstance(s, str) or not s.strip() for s in labels):
            return {}
        names = (site, site + suffix)
        if kind == "specifiedpair":
            names = (*names, f"{site}-({','.join(s.strip().casefold() for s in labels)})")
        if key not in names or site in seen or key in sites:
            return {}
        pool = frozenset(s.strip().casefold() for s in labels)
        if len(pool) != len(labels) or (kind == "mean" and not omitted_pool and len(pool) < 2):
            return {}
        if (kind == "originalhardwarereference" and pool) or (kind == "specifiedpair" and len(pool) != 2):
            return {}
        if not _equal_weights(row.get("negative_weights"), len(pool)):
            return {}
        if reference is not None and pool != reference:
            return {}
        reference = pool
        seen.add(site)
        sites[key] = positive.strip()
    return sites


def registered_spatial_sites(formulas, outputs: Sequence[str], *, allow_pair: bool = False) -> dict[str, str]:
    """Require one verified formula per registered output, before dropping any channels."""
    sites = common_spatial_sites(formulas, allow_pair=allow_pair)
    if not sites or len(sites) != len(outputs) or set(sites) != {name.strip().casefold() for name in outputs}:
        return {}
    return sites
