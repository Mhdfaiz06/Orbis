"""Live traffic coverage check on 5 real Kerala legs (spec 6, phase 3). Needs TOMTOM_API_KEY in .env; makes 5 TomTom
Routing requests (counted against nothing else). Prints live and free-flow minutes per leg and the factor. If live and
free-flow are equal on every leg it says "no live traffic coverage": then rely on learned/simulated factors.

Usage:  python scripts/tomtom_kerala_check.py [--depart 2026-12-15T09:00]
The key is never printed.
"""

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.config import get_settings  # noqa: E402  (loads .env)
from backend.app.traffic.providers import TomTomProvider  # noqa: E402

# (label, from, to): two city legs, one highway, two rural/ghat legs
LEGS = [
    ("Kochi: MG Road -> Fort Kochi", (9.9667, 76.2856), (9.9658, 76.2421)),
    ("Thiruvananthapuram: Thampanoor -> Kovalam", (8.4875, 76.9525), (8.4004, 76.9787)),
    ("NH 66: Aluva -> Thrissur", (10.1076, 76.3516), (10.5276, 76.2144)),
    ("Munnar town -> Mattupetty Dam (rural)", (10.0889, 77.0595), (10.1063, 77.1243)),
    ("Adimali -> Munnar (ghat road)", (10.0116, 76.9548), (10.0889, 77.0595)),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--depart", help="local departure YYYY-MM-DDTHH:MM (default: in 30 minutes)")
    args = parser.parse_args()
    key = get_settings().tomtom_api_key
    if not key:
        print("TOMTOM_API_KEY is not set in .env; nothing to check.")
        return 2
    depart = datetime.fromisoformat(args.depart) if args.depart else datetime.now() + timedelta(minutes=30)
    provider = TomTomProvider(key)
    covered = 0
    print(f"departure {depart:%Y-%m-%d %H:%M}")
    for label, a, b in LEGS:
        factor = provider.factor(a, b, depart)
        if factor is None:
            print(f"  {label:<45} no answer (see the warning above)")
            continue
        covered += factor != 1.0
        print(f"  {label:<45} factor {factor:.3f}")
    if covered == 0:
        print("no live traffic coverage: live and free-flow times are equal on every leg; use learned/simulated factors")
    else:
        print(f"live traffic seen on {covered} of {len(LEGS)} legs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
