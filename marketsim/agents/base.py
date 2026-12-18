from __future__ import annotations

import random
from abc import ABC, abstractmethod

from ..engine.ledger import Account
from ..engine.models import AgentIntent, MarketView


class Agent(ABC):
    """Minimal pluggable agent interface for open-source contributors.

    Implement ``on_step(view, account, rng)`` and return an ``AgentIntent``.
    """

    def __init__(self, agent_id: str, display_name: str, species: str) -> None:
        self.agent_id = agent_id
        self.display_name = display_name
        self.species = species

    @abstractmethod
    def on_step(self, view: MarketView, account: Account, rng: random.Random) -> AgentIntent:
        raise NotImplementedError
