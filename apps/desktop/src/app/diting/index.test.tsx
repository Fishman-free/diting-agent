import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type * as DitingApi from '@/api/diting'
import { getDitingMobileStatus, pairDitingMobile, revokeDitingMobileDevice, startDitingMobile } from '@/api/diting'

vi.mock('@/api/diting', async importOriginal => ({
  ...(await importOriginal<typeof DitingApi>()),
  getDitingMemory: vi.fn(() => new Promise(() => {})),
  getDitingProfile: vi.fn(() => new Promise(() => {})),
  getDitingMobileStatus: vi.fn(),
  pairDitingMobile: vi.fn(),
  revokeDitingMobileDevice: vi.fn(),
  startDitingMobile: vi.fn(),
  stopDitingMobile: vi.fn()
}))

// The model tab embeds the real settings components; their own suites cover
// them. Here we only need to know the hub mounts them.
vi.mock('../settings/model-settings', () => ({
  ModelSettings: () => <div data-testid="stub-model-settings" />
}))
vi.mock('../settings/custom-endpoints-settings', () => ({
  CustomEndpointsSettings: () => <div data-testid="stub-custom-endpoints" />
}))
vi.mock('@/hermes', async importOriginal => ({
  ...(await importOriginal<object>()),
  getGlobalModelInfo: vi.fn(() => Promise.resolve({ model: 'glm-5.3-flash', provider: 'glm' }))
}))

const { DitingHubView } = await import('./index')

function renderAt(path: string) {
  const client = new QueryClient()

  const wrap = (node: ReactNode) => (
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>
    </QueryClientProvider>
  )

  return render(wrap(<DitingHubView />))
}

const STOPPED = { running: false, pid: null, port: null, urls: [], devices: [] }

const RUNNING = {
  running: true,
  pid: 42,
  port: 8765,
  urls: ['http://192.168.1.8:8765/m/'],
  devices: [
    { device_id: 'd1', name: 'Pixel', paired_at: 1_790_000_000, last_seen: 1_790_000_100, revoked: false },
    { device_id: 'd2', name: 'Old phone', paired_at: 1_780_000_000, last_seen: null, revoked: true }
  ]
}

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('diting hub', () => {
  it('opens on Model & API with the model picker, custom endpoints and the live default', async () => {
    renderAt('/diting')

    expect(screen.getByTestId('stub-model-settings')).toBeTruthy()
    expect(screen.getByTestId('stub-custom-endpoints')).toBeTruthy()
    expect((await screen.findByTestId('diting-hub-current-model')).textContent).toContain('glm-5.3-flash')
  })

  it('mounts the profile & memory panel on its tab', () => {
    renderAt('/diting?tab=memory')

    expect(screen.getByTestId('diting-memory-panel')).toBeTruthy()
    expect(screen.queryByTestId('stub-model-settings')).toBeNull()
  })

  it('starts the sync service, pairs with a QR code and lists only live devices', async () => {
    vi.mocked(getDitingMobileStatus).mockResolvedValueOnce(STOPPED).mockResolvedValue(RUNNING)
    vi.mocked(startDitingMobile).mockResolvedValue(RUNNING)
    vi.mocked(pairDitingMobile).mockResolvedValue({
      code: '493021',
      expires_at: 1_790_000_600,
      url: 'http://192.168.1.8:8765/m/#pair=493021',
      ttl_seconds: 600
    })
    vi.mocked(revokeDitingMobileDevice).mockResolvedValue(RUNNING)

    renderAt('/diting?tab=mobile')

    fireEvent.click(await screen.findByRole('button', { name: /Start sync service|启动同步服务/ }))
    await waitFor(() => expect(startDitingMobile).toHaveBeenCalledTimes(1))

    fireEvent.click(await screen.findByRole('button', { name: /Pair a phone|配对手机/ }))
    const pairing = await screen.findByTestId('diting-hub-pairing')
    expect(pairing.textContent).toContain('493021')
    expect(pairing.textContent).toContain('#pair=493021')

    const devices = await screen.findByTestId('diting-hub-devices')
    expect(devices.textContent).toContain('Pixel')
    expect(devices.textContent).not.toContain('Old phone')

    fireEvent.click(screen.getByRole('button', { name: /Pixel/ }))
    await waitFor(() => expect(revokeDitingMobileDevice).toHaveBeenCalledWith('d1'))
  })

  it('says so plainly when the backend has no phone sync', async () => {
    vi.mocked(getDitingMobileStatus).mockRejectedValue(new Error('404'))
    renderAt('/diting?tab=mobile')

    expect(await screen.findByText(/does not provide phone sync|尚未提供手机同步/)).toBeTruthy()
  })
})
