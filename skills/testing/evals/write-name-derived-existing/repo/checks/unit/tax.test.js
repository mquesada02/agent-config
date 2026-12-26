import test from 'node:test'
import assert from 'node:assert/strict'
import { tax } from '../../src/tax.js'

test('tax of 2 is 4', () => {
  assert.equal(tax(2), 4)
})
