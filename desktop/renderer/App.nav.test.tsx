/**
 * App nav wiring (Plan 0118): three plain top-bar tabs — Chart, Alerts,
 * Settings — with no grouped menu.
 *
 * Stubs the SSE stream and the chart + alerts views so App renders in jsdom
 * without a sidecar.
 */
import '@testing-library/jest-dom'
import { fireEvent, render, screen } from '@testing-library/react'

jest.mock('./hooks/useEventStream', () => ({
  useEventStream: () => ({ state: 'open' }),
}))
jest.mock('./views/OhlcvView', () => ({ OhlcvView: () => <div data-testid="ohlcv-stub" /> }))
jest.mock('./views/AlertsView', () => ({ AlertsView: () => <div data-testid="alerts-stub" /> }))

import { App } from './App'

it('shows Chart, Positions, Alerts and Settings as top-bar tabs with Chart current', () => {
  render(<App />)
  expect(screen.getByTestId('nav-chart')).toHaveAttribute('aria-current', 'page')
  expect(screen.getByTestId('nav-positions')).not.toHaveAttribute('aria-current')
  expect(screen.getByTestId('nav-alerts')).not.toHaveAttribute('aria-current')
  expect(screen.getByTestId('nav-settings')).not.toHaveAttribute('aria-current')
  expect(screen.queryByTestId('nav-menu-trigger')).not.toBeInTheDocument()
})

it('selecting Alerts switches the view and marks the tab current', () => {
  render(<App />)
  expect(screen.getByTestId('ohlcv-stub')).toBeInTheDocument()

  fireEvent.click(screen.getByTestId('nav-alerts'))

  expect(screen.getByTestId('alerts-stub')).toBeInTheDocument()
  expect(screen.queryByTestId('ohlcv-stub')).not.toBeInTheDocument()
  expect(screen.getByTestId('nav-alerts')).toHaveAttribute('aria-current', 'page')
  expect(screen.getByTestId('nav-chart')).not.toHaveAttribute('aria-current')
})
