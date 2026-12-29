import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const PUBLIC_PAGES = [
    { path: "/login", ready: 'input[type="email"]' },
    { path: "/privacy", ready: "h1" },
    { path: "/terms", ready: "h1" },
];

for (const { path, ready } of PUBLIC_PAGES) {
    test(`axe: no WCAG A/AA violations on ${path}`, async ({ page }) => {
        await page.goto(path, { waitUntil: "domcontentloaded" });
        await page.locator(ready).first().waitFor({ timeout: 10000 });

        const results = await new AxeBuilder({ page })
            .withTags([
                "wcag2a",
                "wcag2aa",
                "wcag21a",
                "wcag21aa",
                "wcag22aa",
            ])
            .analyze();

        const summary = results.violations.map((violation) => ({
            id: violation.id,
            impact: violation.impact,
            nodes: violation.nodes.map((node) => node.target),
        }));
        expect(summary, `axe violations on ${path}`).toEqual([]);
    });
}
