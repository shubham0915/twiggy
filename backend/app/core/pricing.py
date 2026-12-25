"""Order totals in whole rupees."""

import math
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FeePolicy:
    delivery_fee: int = 0
    packaging_fee: int = 0
    gst_rate: float = 0.0


@dataclass(frozen=True, slots=True)
class Totals:
    subtotal: int
    delivery_fee: int
    packaging_fee: int
    gst: int

    @property
    def payable_total(self) -> int:
        return self.subtotal + self.delivery_fee + self.packaging_fee + self.gst


def compute_totals(lines: Iterable[tuple[int, int]], fees: FeePolicy) -> Totals:
    """`lines` is (unit price, quantity). An empty cart costs nothing."""
    subtotal = sum(price * quantity for price, quantity in lines)
    if subtotal == 0:
        return Totals(0, 0, 0, 0)
    gst = math.floor(subtotal * fees.gst_rate + 0.5)
    return Totals(subtotal, fees.delivery_fee, fees.packaging_fee, gst)
