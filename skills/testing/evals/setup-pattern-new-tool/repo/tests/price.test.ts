import { expect, test } from 'vitest'
import { total } from '../src/price'

test('adds the prices', () => {
  expect(total([2, 3])).toBe(5)
})
