"""Shop models."""

import json
from dataclasses import dataclass


class Entity:
    """Something with an identifier."""

    def key(self) -> str:
        return f"{self.kind()}:{id(self)}"

    def kind(self) -> str:
        return "entity"


@dataclass
class Product(Entity):
    """A product for sale."""

    name: str
    price: float

    def kind(self) -> str:
        return "product"

    def to_json(self) -> str:
        return json.dumps({"key": self.key(), "name": self.name})
