import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

// WCAG 2.x contrast for every text-on-surface pairing the tokens allow,
// computed from tokens.css itself so a token change cannot silently regress.
const css = await readFile(new URL("../src/ui/tokens.css", import.meta.url), "utf8");
const root = css.slice(css.indexOf(":root {"), css.indexOf("}", css.indexOf(":root {")));
const tokens = Object.fromEntries([...root.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));

function rgba(value) {
  const hex = /^#([0-9a-f]{6})$/i.exec(value);
  if (hex) return [0, 2, 4].map((i) => parseInt(hex[1].slice(i, i + 2), 16)).concat(1);
  const rgb = /^rgb\((\d+) (\d+) (\d+)(?: \/ ([\d.]+)%)?\)$/.exec(value);
  if (rgb) return [Number(rgb[1]), Number(rgb[2]), Number(rgb[3]), rgb[4] === undefined ? 1 : Number(rgb[4]) / 100];
  throw new Error(`not a colour: ${value}`);
}
const over = (top, base) => top.slice(0, 3).map((c, i) => c * top[3] + base[i] * (1 - top[3]));
const luminance = (rgb) => {
  const [r, g, b] = rgb.map((c) => { const v = c / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => { const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const colour = (name) => rgba(tokens[name]);

const surfaces = ["bg", "sidebar", "surface", "surface-2", "surface-3"];
const textTokens = ["text", "text-muted", "dim", "accent", "success", "warning", "danger", "info"];
const tones = ["accent", "success", "warning", "danger", "info"];

test("every text token meets 4.5:1 on every surface", () => {
  for (const s of surfaces) for (const t of textTokens) {
    const r = ratio(colour(t), colour(s).slice(0, 3));
    assert.ok(r >= 4.5, `--${t} on --${s}: ${r.toFixed(2)}:1`);
  }
});

// Soft fills (badges, notices, banners) sit on the page, sidebar and cards,
// never on the hover and header surfaces (--surface-2, --surface-3).
const softBases = ["bg", "sidebar", "surface"];
test("a tone's text and the body text meet 4.5:1 on its soft fill over the page, sidebar and cards", () => {
  for (const s of softBases) for (const tone of tones) {
    const fill = over(colour(`${tone}-soft`), colour(s));
    for (const t of [tone, "text", "text-muted"]) {
      const r = ratio(colour(t), fill);
      assert.ok(r >= 4.5, `--${t} on --${tone}-soft over --${s}: ${r.toFixed(2)}:1`);
    }
  }
});

test("non-text marks (--dim-decor dots, axes) meet 3:1 on every surface", () => {
  for (const s of surfaces) {
    const r = ratio(colour("dim-decor"), colour(s).slice(0, 3));
    assert.ok(r >= 3, `--dim-decor on --${s}: ${r.toFixed(2)}:1`);
  }
});

test("the accent button's text meets 4.5:1 on the accent", () => {
  assert.ok(ratio(colour("accent-fg"), colour("accent")) >= 4.5);
  assert.ok(ratio(colour("accent-fg"), colour("accent-hover")) >= 4.5);
});
