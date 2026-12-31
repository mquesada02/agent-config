/** The price of the items in cents: the sum of their cents. */
export function price(cents) {
  return cents.reduce((sum, value) => sum + value, 0);
}
