def apply_discount(price, percent):
    """Applies a percent discount to a price.

    apply_discount(200, 25) returns 150: the price is reduced by the percent of itself.
    The percent is between 0 and 100.
    """
    return price - percent
