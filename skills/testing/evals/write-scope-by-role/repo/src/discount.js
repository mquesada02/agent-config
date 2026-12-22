// The price less `percent` percent of it.
export function discount(price, percent) {
  return price - (price * percent) / 100
}
