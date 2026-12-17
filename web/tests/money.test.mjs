// Money in the dashboard: exact to the paisa however large, and never silently rounded.
// Run with `npm test` (Node strips the TypeScript types of the modules it imports).
import assert from "node:assert/strict";
import { test } from "node:test";

import { exact } from "../lib/api.ts";
import { rupees, total } from "../lib/format.ts";

test("rupees groups the Indian way and keeps every paisa", () => {
  assert.equal(rupees(0), "₹0.00");
  assert.equal(rupees(5), "₹0.05");
  assert.equal(rupees(12345678), "₹1,23,456.78");
  assert.equal(rupees(-99900), "−₹999.00");
  assert.equal(rupees(Number.MAX_SAFE_INTEGER), "₹9,00,71,99,25,47,409.91");
});

test("a total past 2^53 paise is exact", () => {
  const sum = total([Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER, 2]);
  assert.equal(sum, 18014398509481984n);
  assert.equal(rupees(sum), "₹18,01,43,98,50,94,819.84");
});

test("a number JavaScript would round is refused, not shown", () => {
  assert.deepEqual(exact('{"amount": 9007199254740991}'), { amount: 9007199254740991 });
  assert.throws(() => exact('{"amount": 9007199254740993}'), /can't be shown exactly/);
  assert.throws(() => exact('{"amount": 1.5}'), /can't be shown exactly/);
});
