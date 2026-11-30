<!-- Adapted from https://github.com/mattpocock/skills (skills/engineering/tdd), commit d65391149dbb5fe76478e76fa8d5122b2aa5a70e, MIT. See THIRD_PARTY_NOTICES.md. -->

# Testing reference for the developer

Read this before writing the first test of a ticket. It says what a good test is, where tests go,
what to avoid and what to mock. The loop itself (red, green, refactor) is in the developer prompt.

When you explore the codebase, read `GLOSSARY.md` (if it exists) so test names match the
project's domain language, and respect the ADRs in the area you touch.

## What a good test is

A test checks behaviour through a public interface, not implementation details. Code can change
entirely; the test should not. A good test reads like a specification: "user can check out with
a valid cart" says what capability exists and survives a refactor because it does not care about
internal structure.

Characteristics of a good test:

- It tests behaviour a caller cares about.
- It uses the public interface only.
- It survives internal refactors.
- It says WHAT, not HOW.
- It has one logical assertion.

```typescript
// GOOD: observable behaviour
test("user can checkout with valid cart", async () => {
  const cart = createCart();
  cart.add(product);
  const result = await checkout(cart, paymentMethod);
  expect(result.status).toBe("confirmed");
});
```

## Seams: where tests go

A **seam** is the public boundary you test at: the interface where you observe behaviour without
reaching inside. Tests live at seams, never against internals. You cannot test everything, so
pick the seams that cover the critical paths and the complex logic instead of every edge case.

Before the first test, list the seams you will test in `build.md`, one line each: what it catches
and what it misses. BUILD has no approval stop, so you choose them yourself. If you cannot choose
a seam (the plan does not say and the code gives no clear public boundary), that is an
`uncertain` checkpoint: return `blocked` with the question instead of testing an internal.

## Anti-patterns

- **Implementation-coupled**: mocks internal collaborators, tests private methods, or verifies
  through a side channel (querying the database instead of using the interface). The tell: the
  test breaks on a refactor although behaviour has not changed.
- **Tautological**: the assertion recomputes the expected value the way the code does, so it
  passes by construction and can never disagree with the code. Expected values come from an
  independent source: a known literal, a worked example, the spec.
- **Horizontal slicing**: writing all tests first, then all code. Bulk tests check imagined
  behaviour and the shape of things. Work in vertical slices instead: one test, one
  implementation, repeat; each test responds to what the last cycle taught you.

```typescript
// BAD: coupled to internal structure
test("checkout calls paymentService.process", async () => {
  const mockPayment = jest.mock(paymentService);
  await checkout(cart, payment);
  expect(mockPayment.process).toHaveBeenCalledWith(cart.total);
});

// BAD: bypasses the interface to verify
test("createUser saves to database", async () => {
  await createUser({ name: "Alice" });
  const row = await db.query("SELECT * FROM users WHERE name = ?", ["Alice"]);
  expect(row).toBeDefined();
});

// GOOD: verifies through the interface
test("createUser makes user retrievable", async () => {
  const user = await createUser({ name: "Alice" });
  const retrieved = await getUser(user.id);
  expect(retrieved.name).toBe("Alice");
});

// BAD: expected value is recomputed the way the code computes it
test("calculateTotal sums line items", () => {
  const items = [{ price: 10 }, { price: 5 }];
  const expected = items.reduce((sum, i) => sum + i.price, 0);
  expect(calculateTotal(items)).toBe(expected);
});

// GOOD: expected value is an independent literal
test("calculateTotal sums line items", () => {
  expect(calculateTotal([{ price: 10 }, { price: 5 }])).toBe(15);
});
```

## Rules of the loop

- **Red before green.** Write the failing test first, then only enough code to pass it. Do not
  anticipate future tests or add speculative features.
- **One slice at a time.** One seam, one test, one minimal implementation per cycle.
- **Refactor under green.** Tidy up once the test passes, with the tests still passing, before
  the next slice.

## When to mock

Mock at **system boundaries** only: external APIs (payment, email), time and randomness, and
sometimes the database or file system (prefer a test database or a temp directory). Do not mock
your own classes or modules, internal collaborators, or anything you control.

At a boundary, design for easy mocking:

1. Pass the external dependency in instead of creating it inside.
2. Prefer one specific function per external operation over one generic fetcher with conditional
   logic, so each mock returns one shape and a test shows which endpoint it uses.

```typescript
// Easy to mock: the client is passed in
function processPayment(order, paymentClient) {
  return paymentClient.charge(order.total);
}

// Hard to mock: the client is built inside
function processPayment(order) {
  const client = new StripeClient(process.env.STRIPE_KEY);
  return client.charge(order.total);
}
```
