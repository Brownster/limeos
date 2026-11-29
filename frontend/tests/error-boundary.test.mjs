import test from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { loader } from "./helpers/modules.mjs";

// The page error boundary's fallback: the page says it hit a problem, offers
// to try again and keeps a reference; React only shows it in the browser, so
// the fallback is rendered from the state getDerivedStateFromError produces.
const { PageErrorBoundary } = await loader().load("app/ErrorBoundary.tsx");

test("page error boundary: friendly fallback with a retry and a support reference", () => {
  const state = PageErrorBoundary.getDerivedStateFromError(new TypeError("Cannot read properties of undefined (reading 'name')"));
  assert.match(state.failure.reference, /^ui-[0-9a-z]+$/);
  const boundary = new PageErrorBoundary({ children: React.createElement("p", null, "page") });
  boundary.state = state;
  const html = renderToStaticMarkup(boundary.render());
  assert.match(html, /This page hit a problem/);
  assert.match(html, /Try again/);
  assert.match(html, /TypeError: Cannot read properties of undefined/);
  assert.match(html, new RegExp(state.failure.reference));
  boundary.state = { failure: null };
  assert.equal(renderToStaticMarkup(boundary.render()), "<p>page</p>");
});
