import test from 'node:test'
import assert from 'node:assert/strict'
import { stock } from './stock.js'

test('stock of 2 is 1', () => {
  assert.equal(stock(2), 1)
})
