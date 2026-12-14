"""How often Snowlit asks each bibliographic source (principle 9: respect others' services).

arXiv asks API users for no more than one request every 3 seconds; Crossref asks for polite, sequential use;
dblp asks programs not to overload its SPARQL service.
One pacer per service for the whole process, shared by every call site. A request takes the next free slot and
waits for it with asyncio.sleep, holding no lock: other work (and requests to other services) goes on meanwhile.
"""
from __future__ import annotations

import asyncio
import time


class Pacer:
    def __init__(self, interval: float):
        self.interval = interval
        self._next = 0.0
        self.clock = time.monotonic   # replaced by a fake clock in tests
        self.sleep = asyncio.sleep

    async def wait(self) -> None:
        """Return when this request may go: at least `interval` seconds after the previous one's slot."""
        now = self.clock()
        slot = max(now, self._next)
        self._next = slot + self.interval
        if slot > now:
            await self.sleep(slot - now)

    def reset(self) -> None:
        self._next = 0.0


ARXIV = Pacer(3.0)      # https://info.arxiv.org/help/api/tou.html: one request every three seconds
CROSSREF = Pacer(0.25)  # sequential, with a small gap
BIB_IMPORT = Pacer(1.0)  # one .bib entry's lookups (dblp, then maybe Crossref / arXiv) at least a second apart
# dblp's SPARQL service is "rate limited" and programs are asked not to overload it (blog.dblp.org, 2024-09-09,
# which points heavier users to running their own QLever instance); no number is published, so one request a second.
DBLP = Pacer(1.0)
ARXIV_BATCH = 50        # ids per arXiv API request (id_list takes several, comma-separated)
DBLP_PER_LOOKUP = 20    # dblp queries one lookup may send; past that it stops and says so (Dblp.query)
