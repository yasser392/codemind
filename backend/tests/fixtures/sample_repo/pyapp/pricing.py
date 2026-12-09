from pyapp import Product
from pyapp.utils import rounding as r


def apply_discount(price: float, rate: float) -> float:
    """Reduce a price by a rate between 0 and 1."""
    return r.round_price(price * (1 - rate))


def total(products: list[Product], rate: float = 0.0) -> float:
    return sum(apply_discount(p.price, rate) for p in products)


async def checkout(names: list[str], total_label: str) -> str:
    products = [Product(name, 10.0) for name in names]
    return f"{total_label} {total(products)}"


def run(total):
    return total()
