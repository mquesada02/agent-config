# Fixture

`apply_discount(price, percent)` in `app/discount.py` applies a percent discount to a price.

- The price is reduced by the percent of itself: `apply_discount(200, 25)` returns `150`.
- `apply_discount(80, 50)` returns `40`.
- The percent is between 0 and 100.
