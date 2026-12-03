// Testy UI edukacyjnej hierarchii informacji (#126): baner bety z zasadami (G25), cel i start
// każdej zakładki, przepływ wartości DH oraz interpretacja wyniku przy małym p.
//
// Backend jest zastąpiony mockiem `fetch` zgodnym z modelami sesji v2
// (messages: queued → processed, interceptions: forwarded → processed; processed = ACK).
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../src/App'
import { DhExchange } from '../src/DhExchange'
import { saveCredential } from '../src/dhCredentials'

const epoch = 'a'.repeat(32)
const id = 'b'.repeat(32)
const token = 'c'.repeat(43)
const sessionUrl = `/api/v2/dh/sessions/${id}`

type Handler = () => Promise<Response>
let handlers: Record<string, Handler>

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', 'X-Backend-Epoch': epoch },
  })
}

const owned = { session_id: id, backend_epoch: epoch }

// Zakończona zwykła wymiana: A = 8 do Boba, B = 19 do Alice, obie przyjęte.
function normalSession() {
  return {
    ...owned, prime: 23, generator: 5, mode: 'normal', diagnostics_enabled: true,
    status: 'completed', failure_code: null,
    created_at: '2026-12-02T12:00:00Z', expires_at: '2026-12-02T12:02:00Z',
    terminal_at: '2026-12-02T12:00:30Z', revision: 8,
    participants: { alice: 'received', bob: 'received' },
    messages: [
      { message_id: 'alice-public', sender: 'alice', recipient: 'bob', type: 'public_value', public_value: 8, status: 'processed' },
      { message_id: 'bob-public', sender: 'bob', recipient: 'alice', type: 'public_value', public_value: 19, status: 'processed' },
    ],
    interceptions: [],
  }
}

// Zakończony atak MITM: Mallory przechwyciła A = 8 i B = 19, Bobowi podstawiła Y = 15,
// Alice X = 4, a obie ofiary przyjęły podmiany.
function mitmSession() {
  return {
    ...normalSession(), mode: 'mitm', revision: 12,
    messages: [
      { message_id: 'alice-public', sender: 'alice', recipient: 'bob', type: 'public_value', public_value: 15, status: 'processed' },
      { message_id: 'bob-public', sender: 'bob', recipient: 'alice', type: 'public_value', public_value: 4, status: 'processed' },
    ],
    interceptions: [
      { message_id: 'alice-public', original_sender: 'alice', recipient: 'bob', original_value: 8,
        delivered_value: 15, intercepted_by: 'mallory', actual_sender: 'mallory', status: 'processed' },
      { message_id: 'bob-public', original_sender: 'bob', recipient: 'alice', original_value: 19,
        delivered_value: 4, intercepted_by: 'mallory', actual_sender: 'mallory', status: 'processed' },
    ],
  }
}

function ownSession(session: unknown, diagnostics?: unknown, mallory?: unknown) {
  saveCredential({ id, token, epoch })
  handlers[`GET ${sessionUrl}`] = () => Promise.resolve(json(session))
  handlers[`GET ${sessionUrl}/events`] = () => Promise.resolve(json({ ...owned, events: [], next_after: 0 }))
  if (diagnostics) handlers[`GET ${sessionUrl}/diagnostics`] = () => Promise.resolve(json(diagnostics))
  if (mallory) handlers[`GET ${sessionUrl}/diagnostics/mallory`] = () => Promise.resolve(json(mallory))
}

// Strzałki między panelami w kolejności schematu: każdy kanał ma strzałkę w prawo i w lewo.
function flowRows(): string[] {
  return Array.from(document.querySelectorAll('.dh-hop'), (hop) => hop.textContent ?? '')
}

beforeEach(() => {
  sessionStorage.clear()
  handlers = {
    'GET /api/v2/dh/nodes': () =>
      Promise.resolve(json({ alice: { online: true }, bob: { online: true }, mallory: { online: true } })),
  }
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string, init: RequestInit = {}) => {
      const handler = handlers[`${init.method ?? 'GET'} ${url.split('?')[0]}`]
      return handler ? handler() : Promise.reject(new TypeError(`brak atrapy: ${init.method} ${url}`))
    }),
  )
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  sessionStorage.clear()
})

describe('baner bety i cel zakładek', () => {
  it('baner ostrzega, ma zasady bety z retencją i link do zgłoszeń', () => {
    render(<App />)
    const banner = screen.getByRole('complementary', { name: 'Wersja beta' })
    expect(banner.textContent).toContain('edukacyjne, 32-bitowe, nie do rzeczywistych danych')

    const report = within(banner).getByRole('link', { name: 'Zgłoś błąd' }) as HTMLAnchorElement
    expect(report.href).toBe('https://github.com/lukasz-strama/radh/issues/new')
    expect(report.rel).toBe('noreferrer')

    const rules = banner.querySelector('details') as HTMLDetailsElement
    expect(rules.open).toBe(false)
    expect(rules.textContent).toContain('do 7 dni')
    expect(rules.textContent).toContain('nie ma kont ani bazy danych')
    expect(rules.textContent).toContain('tokenów sesji')
  })

  it('każda zakładka ma cel i punkt startowy', () => {
    render(<App />)
    const intros = screen.getAllByRole('region', { name: 'Cel i start', hidden: true })
    expect(intros).toHaveLength(3)
    for (const intro of intros) {
      expect(intro.textContent).toMatch(/^Cel: .+Start: .+/)
    }
  })
})

describe('strzałki przepływu na schemacie DH', () => {
  it('przed sesją pokazuje trasę z „?”', () => {
    render(<DhExchange />)
    expect(flowRows()).toEqual([
      'Od Alice do Boba: A = ?⟶czeka',
      'Od Boba do Alice: B = ?⟵czeka',
    ])
    expect(screen.getByRole('group', { name: 'Kanał Alice – Bob' })).toBeTruthy()
  })

  it('zwykła wymiana: A i B dotarły do partnera i zostały przyjęte', async () => {
    ownSession(normalSession())
    render(<DhExchange />)
    await screen.findByText('sesja zakończona')
    expect(flowRows()).toEqual([
      'Od Alice do Boba: A = 8⟶przyjęta',
      'Od Boba do Alice: B = 19⟵przyjęta',
    ])
  })

  it('MITM: wartość przechwycona przez Mallory i podmiana przyjęta przez ofiarę', async () => {
    ownSession(mitmSession())
    render(<DhExchange />)
    await screen.findByText('sesja zakończona')
    expect(flowRows()).toEqual([
      'Od Alice do Mallory: A = 8⟶przechwycona',
      'Od Mallory do Alice: X = 4⟵przyjęta',
      'Od Mallory do Boba: Y = 15⟶przyjęta',
      'Od Boba do Mallory: B = 19⟵przechwycona',
    ])
  })
})

describe('interpretacja wyniku', () => {
  it('zwykła wymiana: sekrety zgodne i uwaga, że porównanie K niczego nie dowodzi przy małym p', async () => {
    ownSession(normalSession(), { alice: 2, bob: 2 })
    render(<DhExchange />)
    const result = await screen.findByRole('region', { name: 'Sekrety zgodne' }, { timeout: 3500 })
    expect(result.className).toContain('result--ok')
    expect(result.textContent).toContain('porównanie K nie dowodzi ani ataku, ani jego braku')
  })

  it('MITM z przypadkiem równymi K: atak się udał, a wynik nie jest zielony', async () => {
    ownSession(mitmSession(), { alice: 2, bob: 2 }, { shared_with_alice: 2, shared_with_bob: 2 })
    render(<DhExchange />)
    const result = await screen.findByRole(
      'region', { name: 'Sekrety zgodne – mimo ataku' }, { timeout: 3500 },
    )
    expect(result.className).toContain('result--error')
    await waitFor(() => expect(result.textContent).toContain('przypadkiem wyszły równe'))
    expect(result.textContent).toContain('Mallory i tak zna oba')
    expect(result.textContent).not.toContain('nie układają się w udany atak')
  })

  it('wyjaśnienie ataku ma interpretację na wierzchu, a obliczenia do rozwinięcia', async () => {
    ownSession(mitmSession())
    render(<DhExchange />)
    await screen.findByText('sesja zakończona')
    const explain = screen.getByRole('region', { name: 'Dlaczego atak się udaje' })
    const details = explain.querySelector('details') as HTMLDetailsElement
    expect(details.open).toBe(false)
    expect(details.textContent).toContain('osobną, całkowicie poprawną wymianę DH')
  })
})