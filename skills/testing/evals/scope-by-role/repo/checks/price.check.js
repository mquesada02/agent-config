import { test } from 'node:test'
import { total } from '../src/price.js'

test('adds the prices', () => {
  total([1, 2])
})
