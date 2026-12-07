"""Loads the product catalog, the competitor cross-reference sheet and customers."""

import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

DATA_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Product:
    part_number: str
    description: str
    category: str
    unit: str
    status: str
    replaced_by: Optional[str]


@dataclass(frozen=True)
class CrossRef:
    competitor: str
    competitor_part_number: str
    ridgeline_part_number: str
    notes: str
    last_verified: Optional[str]


@dataclass(frozen=True)
class Customer:
    customer_id: str
    name: str


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


class Catalog:
    def __init__(self, data_dir: Path = DATA_DIR):
        self.products: Dict[str, Product] = {}
        with open(data_dir / "products.csv", newline="") as fh:
            for row in csv.DictReader(fh):
                self.products[row["part_number"]] = Product(
                    part_number=row["part_number"],
                    description=row["description"],
                    category=row["category"],
                    unit=row["unit"],
                    status=row["status"],
                    replaced_by=row["replaced_by"] or None,
                )

        self.cross_refs: Dict[str, List[CrossRef]] = defaultdict(list)
        with open(data_dir / "cross_reference.csv", newline="") as fh:
            for row in csv.DictReader(fh):
                ref = CrossRef(
                    competitor=row["competitor"],
                    competitor_part_number=row["competitor_part_number"],
                    ridgeline_part_number=row["ridgeline_part_number"],
                    notes=row["notes"],
                    last_verified=row["last_verified"] or None,
                )
                self.cross_refs[normalize_competitor_pn(ref.competitor_part_number)].append(ref)

        self.customers: List[Customer] = []
        with open(data_dir / "customers.csv", newline="") as fh:
            for row in csv.DictReader(fh):
                self.customers.append(Customer(row["customer_id"], row["name"]))

    def find_customer(self, sender: str = "", body: str = "") -> Optional[Customer]:
        """Match by company name in the body (signature), then by the sender's email domain."""
        body_lower = body.lower()
        for customer in self.customers:
            if customer.name.lower() in body_lower:
                return customer
        m = re.search(r"@([A-Za-z0-9.-]+)", sender)
        if not m:
            return None
        label = _compact(m.group(1).split(".")[0])
        if len(label) < 4:
            return None
        for customer in self.customers:
            name = _compact(customer.name)
            if name == label or name.startswith(label) or label.startswith(name):
                return customer
        return None


def normalize_competitor_pn(pn: str) -> str:
    return re.sub(r"[\s]", "", pn.upper())
