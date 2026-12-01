"""Billing configuration loader."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BillingConfig:
    env: str
    default_currency: str
    tax_rate_bps: int
    api_key: str
    webhook_secret: str


def load_billing_config(env_path: str | Path) -> BillingConfig:
    """Parse a dotenv-style billing configuration file."""
    path = Path(env_path)
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip()

    return BillingConfig(
        env=values.get("BILLING_ENV", "dev"),
        default_currency=values.get("BILLING_DEFAULT_CURRENCY", "USD"),
        tax_rate_bps=int(values["BILLING_TAX_RATE"]),
        api_key=values["BILLING_API_KEY"],
        webhook_secret=values["BILLING_WEBHOOK_SECRET"],
    )
