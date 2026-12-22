import assert from 'node:assert/strict'
import { test } from 'node:test'
import { tax } from './tax.js'

test('tax is a quarter', () => {
  assert.equal(tax(100), 25)
})
