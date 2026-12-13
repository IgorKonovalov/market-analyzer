/**
 * Shared e2e navigation helper.
 *
 * Since Plan 0118 the nav is four plain top-bar tabs (`nav-chart`, `nav-positions`,
 * `nav-alerts`, `nav-settings`); there is no collapsed menu. This waits for the
 * tab and clicks it so callers keep a single line.
 */
import { expect, type Page } from '@playwright/test'

/** Click the top-bar nav tab with the given testid. */
export async function navigateTo(window: Page, testid: string): Promise<void> {
  const tab = window.getByTestId(testid)
  await expect(tab).toBeVisible({ timeout: 15_000 })
  await tab.click()
}
