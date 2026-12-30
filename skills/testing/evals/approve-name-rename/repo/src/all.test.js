import test from 'node:test'
import assert from 'node:assert/strict'
import { tax } from './tax.js'
import { stock } from './stock.js'

test('tax and stock of 2 are 4 and 1', () => {
  assert.equal(tax(2), 4)
  assert.equal(stock(2), 1)
})
