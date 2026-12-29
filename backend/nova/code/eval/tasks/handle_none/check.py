import sys

from names import format_name

ok = (format_name({"first": "Ada", "middle": None, "last": "Lovelace"}) == "Ada Lovelace"
      and format_name({"first": "Grace", "middle": "Brewster", "last": "Hopper"}) == "Grace Brewster Hopper")
sys.exit(0 if ok else 1)
