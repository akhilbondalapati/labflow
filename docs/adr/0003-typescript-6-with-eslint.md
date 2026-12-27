# ADR 0003: TypeScript 6 with ESLint

Status: accepted, 2026-12-27

## Context

Vite's current template uses TypeScript 7 with oxlint. The specification asks for ESLint.
The type-aware rules come from `typescript-eslint`, and version 8.77 supports only
TypeScript below 6.1.

## Decision

Pin TypeScript to 6.0 and use ESLint with `typescript-eslint`'s strict, type-checked rules.

## Consequences

- Lint catches mistakes that need type information, such as unhandled promises.
- Type checking is slower than with TypeScript 7. At this size it does not matter.
- `eslint-plugin-jsx-a11y` does not support ESLint 10 yet, so accessibility is not linted.
  Session 14 will check it in a real browser instead.
- Move to TypeScript 7 once `typescript-eslint` supports it.
