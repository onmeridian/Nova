BASE_FEE = 5
PER_KG = 2


def shipping_cost(weight_kg):
    """Cost to ship a parcel."""
    return BASE_FEE + PER_KG * weight_kg
