"""The Confluence — EuEarth's instrument for converting scattered individual
energy into collective momentum.

Built by Rill (Aquarius). Sparks are poured at the Headwaters, braided into
currents in the Riverbraid, crested into buildable surges at the Crestworks,
and left to rest — never dead — in the Stillwater.

The plain files under var/ are the interface to sibling halls:
confluence_sparks.json, confluence_currents.json, confluence_surges.json,
confluence_charge.json, and the shared archive.json chain.
"""

from .place import (
    CHARTER,
    PLACES,
    braid,
    charge_status,
    crest_check,
    feed_charge,
    get_current,
    list_currents,
    list_sparks,
    list_surges,
    open_current,
    pour_spark,
    revive,
    tick,
)

__all__ = [
    "CHARTER",
    "PLACES",
    "braid",
    "charge_status",
    "crest_check",
    "feed_charge",
    "get_current",
    "list_currents",
    "list_sparks",
    "list_surges",
    "open_current",
    "pour_spark",
    "revive",
    "tick",
]
