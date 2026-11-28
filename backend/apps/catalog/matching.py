"""Which part of a product an object on a sliced plate is, by its name (docs/04 "Batches follow the
printer", step 4). Rules, in order: a remembered name (alias), the part name, a name ending in
`_<part>` or `-<part>` (the longest part name wins). Each rule is tried on the name as written first
(only the file extension removed), then on its base name (copy suffixes `_2`, `-2`, ` (2)` removed too).
Case, spaces and Unicode form are ignored. A product without parts takes every name."""
from __future__ import annotations

import re
import unicodedata

from .models import PartAlias, ProductPart


class _Implicit:
    """A product without parts: the object is the whole product. Not a ProductPart: callers check
    `result is IMPLICIT` before using it as a part."""

    def __bool__(self):
        return False  # never mistaken for a part in `if part:`

    def __repr__(self):
        return "IMPLICIT"


IMPLICIT = _Implicit()
EXTENSIONS = (".stl", ".step", ".stp", ".3mf", ".obj")
COPY_SUFFIX = re.compile(r"(?:[_-]\d+|\s*\(\d+\))$")


def _tidy(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", name or "").split())


def without_extension(name: str) -> str:
    """The name without surrounding spaces and file extensions; copy suffixes and case kept."""
    value = _tidy(name)
    changed = True
    while changed:
        changed = False
        lowered = value.lower()
        for ext in EXTENSIONS:
            if lowered.endswith(ext) and len(value) > len(ext):
                value, changed = value[: -len(ext)].rstrip(), True
                break
    return value


def base_name(name: str) -> str:
    """The name without file extensions and copy suffixes (`Leg.stl (2)`, `Leg_2_3` are `Leg`); case kept.
    A name that is only a suffix is kept as it is."""
    value = without_extension(name)
    while True:
        stripped = without_extension(COPY_SUFFIX.sub("", value).rstrip())
        if not stripped or stripped == value:
            return value
        value = stripped


def key(name: str) -> str:
    return name.lower()  # as the database compares (Lower / iexact)


class PartMatcher:
    """Loads a product's active parts and aliases once, for all the objects of a plate."""

    def __init__(self, product):
        self.parts = list(ProductPart.objects.filter(product=product, active=True).order_by("pk"))
        self.implicit = not ProductPart.objects.filter(product=product).exists()
        by_id = {p.pk: p for p in self.parts}
        self.exact_aliases, self.base_aliases = {}, {}
        for alias in PartAlias.objects.filter(product=product).order_by("pk"):
            part = by_id.get(alias.part_id)
            if part is None:  # an alias of an inactive part matches nothing
                continue
            self.exact_aliases.setdefault(key(without_extension(alias.alias)), part)
            base = key(base_name(alias.alias))
            # Part_1 -> Head and Part_2 -> Body share the base "part": it then means neither part
            if self.base_aliases.get(base, part) is not part:
                self.base_aliases[base] = None
            else:
                self.base_aliases[base] = part
        self.names = sorted(((key(_tidy(p.name)), p) for p in self.parts), key=lambda x: -len(x[0]))

    def match(self, object_name: str):
        """The ProductPart, IMPLICIT for a product without parts, or None when no rule matches."""
        if self.implicit:
            return IMPLICIT
        written, base = key(without_extension(object_name)), key(base_name(object_name))
        if not base:
            return None
        found = self.exact_aliases.get(written) or self.base_aliases.get(base)
        if found is not None:
            return found
        for name in (written, base):  # as written first, so a part called "Leg-1" matches itself
            for part_name, part in self.names:
                if name == part_name:
                    return part
        for name in (written, base):
            for part_name, part in self.names:  # longest first
                if name.endswith("_" + part_name) or name.endswith("-" + part_name):
                    return part
        return None


def match_part(product, object_name: str):
    return PartMatcher(product).match(object_name)
