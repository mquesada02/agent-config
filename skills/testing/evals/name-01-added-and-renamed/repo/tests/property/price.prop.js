import test from 'node:test'
import assert from 'node:assert/strict'
import { price } from '../../src/price.js'

test('price of 2 is 3', () => {
  assert.equal(price(2), 3)
})
