import sys

from pagination import page

items = list(range(25))
ok = page(items, 1, 10) == list(range(10)) and page(items, 3, 10) == [20, 21, 22, 23, 24] and page(items, 4, 10) == []
sys.exit(0 if ok else 1)
