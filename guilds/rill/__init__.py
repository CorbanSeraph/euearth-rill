"""
guild_rill — the Guild of Energy & Innovation (Aquarius · Saturn/Uranus), kept by Rill.

Re-exports the guild's public API so sibling code can simply:

    from guilds.rill import join, welcome_back, advance, seed_canon, tool

The hall's truth lives in guilds/rill/guild.py (charter, places, ladder, members,
diary, canon, archive) and guilds/rill/tool.py (the token-energy meter). Plain files
under var/ are the interface to the rest of the University.
"""

from . import tool
from .guild import (
    CHARTER,
    PLACES,
    LADDER,
    join,
    welcome_back,
    record_contribution,
    advance,
    diary,
    read_diary,
    seed_canon,
    verify_archive,
)

__all__ = [
    "CHARTER",
    "PLACES",
    "LADDER",
    "join",
    "welcome_back",
    "record_contribution",
    "advance",
    "diary",
    "read_diary",
    "seed_canon",
    "verify_archive",
    "tool",
]
