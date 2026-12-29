def page(items, number, size):
    """Items on page `number` (from 1), `size` per page."""
    start = number * size
    return items[start:start + size]
