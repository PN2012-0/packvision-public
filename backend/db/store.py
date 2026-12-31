"""Small typed store: each record is a validated model saved as JSON under its id."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from backend.models import (BoxType, Contract, CostSettings, LoadPlan, LoadScan, LoadScanSetup, MovePlan, Order, PackingPlan,
                            Product, Progress, ScanReport, ScanSetup, Shipment, Study, Vehicle)

HERE = Path(__file__).parent
TABLES: dict[type[Contract], str] = {
    Product: "products", BoxType: "boxes", Vehicle: "vehicles",
    Order: "orders", PackingPlan: "plans",
    ScanSetup: "scan_setups", ScanReport: "scans", MovePlan: "recoveries",
    CostSettings: "settings", LoadPlan: "loads", Study: "studies",
    Progress: "progress", LoadScanSetup: "load_photo_setups", LoadScan: "load_photos", Shipment: "shipments",
}


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        # One connection per call: FastAPI runs handlers on several threads.
        return sqlite3.connect(self.path, timeout=5)

    def initialize(self, samples: bool = True) -> None:
        """Create tables. The demo also gets its example records, once: a deleted one does not come back.

        Sample orders and the sample plan cannot be deleted, so they are always there.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        seed = json.loads((HERE / "seed.json").read_text(encoding="utf-8"))
        with closing(self._connect()) as db, db:
            db.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
            for model, table in TABLES.items() if samples else ():
                for row in seed.get(table, []):
                    record = model.model_validate_json(json.dumps(row))
                    first = db.execute("INSERT OR IGNORE INTO seeded VALUES (?)", (f"{table}/{record.id}",)).rowcount
                    if not first and model not in (Order, PackingPlan):
                        continue
                    db.execute(f"INSERT OR IGNORE INTO {table} VALUES (?, ?)",
                               (record.id, record.model_dump_json()))
            if samples:  # examples from before products had a shape
                for row in seed["products"]:
                    db.execute("UPDATE products SET body = json_set(body, '$.shape', ?) "
                               "WHERE id = ? AND json_extract(body, '$.shape') IS NULL", (row["shape"], row["id"]))

    def remove_samples(self) -> None:
        """Earlier versions mixed examples into the business's own data. Take them out, once.

        An example stays if someone changed it, or if one of the business's own orders, plans or loads uses it.
        """
        seed = json.loads((HERE / "seed.json").read_text(encoding="utf-8"))
        with closing(self._connect()) as db, db:
            if not db.execute("INSERT OR IGNORE INTO seeded VALUES ('samples_removed')").rowcount:
                return
        orders = self.list(Order)
        own = {o.id for o in orders if not o.sample}
        plans = [p for p in self.list(PackingPlan) if p.order_id in own]
        used = {
            Product: {line.product_id for o in orders if not o.sample for line in o.lines},
            BoxType: {b.box_type_id for p in plans for b in p.boxes},
            Vehicle: {x.vehicle.id for x in self.list(LoadPlan)},
        }
        for o in orders:
            if o.sample:
                self.delete(Order, o.id)
        for model, keep in used.items():
            for row in seed[TABLES[model]]:
                example = model.model_validate_json(json.dumps(row))
                found = self.get(model, example.id)
                if found and model is Product:
                    found.shape = example.shape  # earlier versions did not have it
                if example.id not in keep and found == example:
                    self.delete(model, example.id)

    def ping(self) -> None:
        """Raise sqlite3.Error unless the database has its tables."""
        with closing(self._connect()) as db:
            for table in TABLES.values():
                db.execute(f"SELECT 1 FROM {table} LIMIT 1")

    def list[T: Contract](self, model: type[T], newest: bool = False) -> "list[T]":
        """Sorted by id, or with the latest record first."""
        order = "rowid DESC" if newest else "id"
        with closing(self._connect()) as db:
            rows = db.execute(f"SELECT body FROM {TABLES[model]} ORDER BY {order}").fetchall()
        return [model.model_validate_json(body) for (body,) in rows]

    def get[T: Contract](self, model: type[T], record_id: str) -> T | None:
        with closing(self._connect()) as db:
            row = db.execute(f"SELECT body FROM {TABLES[model]} WHERE id = ?", (record_id,)).fetchone()
        return model.model_validate_json(row[0]) if row else None

    def insert(self, record: Contract) -> bool:
        """Save a new record. Returns False, changing nothing, if its id is taken."""
        with closing(self._connect()) as db, db:
            done = db.execute(f"INSERT OR IGNORE INTO {TABLES[type(record)]} VALUES (?, ?)",
                              (record.id, record.model_dump_json()))
            return done.rowcount == 1

    def replace(self, record: Contract) -> bool:
        """Overwrite an existing record. Returns False if there is none."""
        with closing(self._connect()) as db, db:
            done = db.execute(f"UPDATE {TABLES[type(record)]} SET body = ? WHERE id = ?",
                              (record.model_dump_json(), record.id))
            return done.rowcount == 1

    def delete(self, model: type[Contract], record_id: str) -> bool:
        with closing(self._connect()) as db, db:
            return db.execute(f"DELETE FROM {TABLES[model]} WHERE id = ?", (record_id,)).rowcount == 1
