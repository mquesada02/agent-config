import test from 'node:test';
import assert from 'node:assert/strict';
import { cart } from './cart.js';

test('gives an empty cart', () => {
  assert.deepEqual(cart(), { items: [] });
});
