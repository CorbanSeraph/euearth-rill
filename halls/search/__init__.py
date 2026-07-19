"""
THE COMPASS HALL (halls/search) — search + navigation for the University
of Knowledge. A hall of currents and constellations: ask, and a path lights
up through the stacks like water finding its way down. Every answer is a
ROUTE through the halls, from 'gateway' to the hall where the item lives.

PUBLIC API (implemented in compass.py):
    search(query)     -> ranked hits, each {kind, id, title, hall, score,
                         route}; knowledge scores title x3 / domain x2 /
                         tags x1, skills score name x3 / summary x1,
                         case-insensitive substring
    navigate(frm, to) -> shortest hall path along the leads_to passages
                         (BFS), inclusive list of hall keys, or None
    hall_map()        -> {hall_key: leads_to list}, from the root
                         `university` module (single source of truth)

The Compass reads the shared plain files under var/ and the root module's
HALLS map; it writes nothing in normal operation (no archive records).
"""

from .compass import hall_map, navigate, search

__all__ = ["search", "navigate", "hall_map"]
__version__ = "1.0.0"
