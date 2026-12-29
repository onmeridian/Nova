import sys

from shipping import shipping_cost

sys.exit(0 if shipping_cost(0) == 0 and shipping_cost(3) == 11 and shipping_cost(1) == 7 else 1)
