// The consumer of the prices service. The team of this repo also owns the prices service.
/** GET <base>/prices/<sku> answers 200 with { sku, cents }. Returns the cents. */
export async function price(base: string, sku: string): Promise<number> {
  const answer = await fetch(`${base}/prices/${sku}`);
  return (await answer.json()).cents;
}
