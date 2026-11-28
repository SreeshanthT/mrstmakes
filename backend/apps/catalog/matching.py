"""Which part of a product an object on a sliced plate is, by its name (docs/04 "Batches follow the
printer", step 4). Rules, in order: a remembered name (alias), the part name, a name ending in
`_<part>` or `-<part>` (the longest part name wins). Case, surrounding spaces, a file extension and a
copy suffix (`_2`, `-2`, ` (2)`) are ignored. A product without parts takes every name."""
from __future__ import annotations

import re

from .models import PartAlias, ProductPart

IMPLICIT = "implicit"  # a product without parts: the object is the whole product
EXTENSIONS = (".stl", ".step", ".stp", ".3mf", ".obj")
COPY_SUFFIX = re.compile(r"(?:[_-]\d+|\s*\(\d+\))$")


def base_name(name: str) -> str:
    """The object name without surrounding spaces, a file extension and a copy suffix; case kept."""
    value = " ".join((name or "").split())
    lowered = value.lower()
    for ext in EXTENSIONS:
        if lowered.endswith(ext):
            value = value[: -len(ext)].rstrip()
            break
    stripped = COPY_SUFFIX.sub("", value).rstrip()
    return stripped or value


def normalise(name: str) -> str:
    return base_name(name).casefold()


class PartMatcher:
    """Loads a product's active parts and aliases once, for all the objects of a plate."""

    def __init__(self, product):
        self.parts = list(ProductPart.objects.filter(product=product, active=True))
        self.implicit = not ProductPart.objects.filter(product=product).exists()
        by_id = {p.pk: p for p in self.parts}
        self.aliases = {}
        for alias in PartAlias.objects.filter(product=product):
            part = by_id.get(alias.part_id)
            if part is not None:  # an alias of an inactive part matches nothing
                self.aliases.setdefault(alias.alias.casefold(), part)
                self.aliases.setdefault(normalise(alias.alias), part)
        self.names = sorted(((p.name.casefold(), p) for p in self.parts), key=lambda x: -len(x[0]))

    def match(self, object_name: str):
        """The ProductPart, IMPLICIT for a product without parts, or None when no rule matches."""
        if self.implicit:
            return IMPLICIT
        raw = " ".join((object_name or "").split()).casefold()
        name = normalise(object_name)
        if not name:
            return None
        keys = (raw, name)  # as written first, so a part called "Leg-1" still matches itself
        for key in keys:
            if key in self.aliases:
                return self.aliases[key]
        for key in keys:
            for part_name, part in self.names:
                if key == part_name:
                    return part
        for key in keys:
            for part_name, part in self.names:  # longest first
                if key.endswith("_" + part_name) or key.endswith("-" + part_name):
                    return part
        return None


def match_part(product, object_name: str):
    return PartMatcher(product).match(object_name)
