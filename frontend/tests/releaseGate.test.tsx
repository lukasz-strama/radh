// Dowody G06/G15 z docs/security/release-gate.md dla UI (#125), uzupełniające testy
// w dhApi.unit.test.tsx i dhExchange.test.tsx:
// – expired 200 usuwa K z widoku i zatrzymuje polling, zachowując token do DELETE;
// – wartości z API (komunikaty błędów, odszyfrowany tekst) są renderowane jako tekst,
//   a próby HTML/JS niczego nie wstrzykują;
// – poświadczenia sesji są tylko w sessionStorage karty, nigdy w localStorage.
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DhExchange } from '../src/DhExchange'
import { RsaView } from '../src/RsaView'
import { currentCredential, saveCredential } from '../src/dhCredentials'

const epoch = 'a'.repeat(32)
const id = 'b'.repeat(32)
const token = 'c'.repeat(43)
const sessionUrl = `/api/v2/dh/sessions/${id}`
// Wstrzyknięcie, które wykonałoby skrypt, gdyby trafiło do DOM jako HTML.
const PAYLOAD = '<img src=x onerror="window.__radhXss=1">'

type Handler = (init: RequestInit) => Promise<Response>
let handlers: Record<string, Handler>
let fetchMock: ReturnType<typeof vi.fn>

function json(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', 'X-Backend-Epoch': epoch },
  })
}

// Zwykła wymiana p = 23, g = 5 po obu ACK; status do podmiany na expired.
function classicSession(status: 'completed' | 'expired') {
  return {
    session_id: id, backend_epoch: epoch, prime: 23, generator: 5, mode: 'normal',
    diagnostics_enabled: true, status, failure_code: null,
    created_at: '2026-11-30T12:00:00Z', expires_at: '2026-11-30T12:02:00Z',
    terminal_at: '2026-11-30T12:00:30Z', revision: 8,
    participants: { alice: 'received', bob: 'received' },
    messages: [
      { message_id: 'alice-public', sender: 'alice', recipient: 'bob', type: 'public_value', public_value: 8, status: 'processed' },
      { message_id: 'bob-public', sender: 'bob', recipient: 'alice', type: 'public_value', public_value: 19, status: 'processed' },
    ],
    interceptions: [],
  }
}

function calls(method: string, url: string): number {
  return fetchMock.mock.calls.filter(
    ([callUrl, init]) => callUrl === url && ((init as RequestInit)?.method ?? 'GET') === method,
  ).length
}

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
  delete (window as { __radhXss?: number }).__radhXss
  handlers = {
    'GET /api/v2/dh/nodes': () =>
      Promise.resolve(json({ alice: { online: true }, bob: { online: true }, mallory: { online: true } })),
  }
  fetchMock = vi.fn((url: string, init: RequestInit = {}) => {
    const handler = handlers[`${init.method ?? 'GET'} ${url.split('?')[0]}`]
    if (!handler) return Promise.reject(new TypeError(`brak atrapy: ${init.method} ${url}`))
    return handler(init)
  })
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  sessionStorage.clear()
})

describe('G06/G15: wygaśnięcie sesji', () => {
  it('expired 200 usuwa K z widoku i zatrzymuje polling, a token zostaje do DELETE', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    saveCredential({ id, token, epoch })
    let status: 'completed' | 'expired' = 'completed'
    handlers[`GET ${sessionUrl}`] = () => Promise.resolve(json(classicSession(status)))
    handlers[`GET ${sessionUrl}/events`] = () =>
      Promise.resolve(json({ session_id: id, backend_epoch: epoch, events: [], next_after: 0 }))
    handlers[`GET ${sessionUrl}/diagnostics`] = () => Promise.resolve(json({ alice: 2, bob: 2 }))
    handlers[`DELETE ${sessionUrl}`] = () => Promise.resolve(json(null, 204))
    render(<DhExchange />)
    await screen.findByText('sesja zakończona')

    // Pierwsze odpytanie po wczytaniu sesji pobiera K z diagnostyki.
    await act(() => vi.advanceTimersByTimeAsync(2_000))
    await screen.findByRole('heading', { name: 'Sekrety zgodne' })

    // Kolejne sprawdzenie zakończonej sesji widzi, że wygasła.
    status = 'expired'
    await act(() => vi.advanceTimersByTimeAsync(15_000))
    await screen.findByText(/Sesja wygasła/)
    expect(screen.queryByRole('heading', { name: 'Sekrety zgodne' })).toBeNull()
    const alice = screen.getByRole('region', { name: 'Alice' })
    const secret = within(alice).getByText(/Wspólny sekret/).closest('.dh-value') as HTMLElement
    // Liczba K znika; zostaje tylko informacja, że zna je wyłącznie proces węzła.
    expect(secret.querySelector('output')).toBeNull()
    expect(secret.textContent).toContain('zna go tylko proces Alice')

    // Polling stoi, a poświadczenie zostaje, żeby Reset mógł usunąć sesję z serwera.
    const reads = calls('GET', sessionUrl)
    await act(() => vi.advanceTimersByTimeAsync(60_000))
    expect(calls('GET', sessionUrl)).toBe(reads)
    expect(currentCredential()?.token).toBe(token)

    await user.click(screen.getByRole('button', { name: 'Reset' }))
    await waitFor(() => expect(calls('DELETE', sessionUrl)).toBe(1))
    expect(currentCredential()).toBeNull()
  })
})

describe('G15: wartości z API jako tekst', () => {
  it('komunikat błędu backendu z HTML jest pokazany dosłownie', async () => {
    const user = userEvent.setup()
    handlers['POST /api/v2/dh/sessions'] = () =>
      Promise.resolve(json({ error: { code: 'TEST_REJECTED', message: PAYLOAD } }, 422))
    render(<DhExchange />)
    await waitFor(() => expect(calls('GET', '/api/v2/dh/nodes')).toBeGreaterThan(0))

    await user.click(screen.getByRole('button', { name: 'Rozpocznij sesję' }))
    expect((await screen.findByRole('alert')).textContent).toContain(PAYLOAD)
    expect(document.querySelector('img')).toBeNull()
    expect((window as { __radhXss?: number }).__radhXss).toBeUndefined()
  })

  it('odszyfrowany tekst z HTML jest pokazany dosłownie w wyniku i tabeli', async () => {
    const user = userEvent.setup()
    handlers['POST /api/v1/rsa/demo/keygen'] = () => Promise.resolve(json({ n: 3233, e: 17, d: 2753, phi: 3120 }))
    // Szyfrogramy w zakresie modułu, po jednym na bajt – ich wartość nie ma tu znaczenia.
    handlers['POST /api/v1/rsa/demo/text/encrypt'] = (init) => {
      const bytes = new TextEncoder().encode(JSON.parse(init.body as string).text)
      return Promise.resolve(json({ ciphertexts: Array.from(bytes, (byte) => byte + 1) }))
    }
    handlers['POST /api/v1/rsa/demo/text/decrypt'] = () => Promise.resolve(json({ text: PAYLOAD }))
    render(<RsaView />)
    const keygen = within(screen.getByRole('form', { name: 'Generowanie kluczy' }))
    await user.click(keygen.getByRole('button', { name: 'Generuj klucze' }))
    await keygen.findByText('2753')
    await user.click(keygen.getByRole('button', { name: 'Użyj klucza publicznego' }))
    await user.click(keygen.getByRole('button', { name: 'Użyj klucza prywatnego' }))
    await user.click(screen.getByRole('radio', { name: 'Tekst' }))
    const encrypt = within(screen.getByRole('form', { name: 'Szyfrowanie' }))
    // user.type traktuje „{” i „[” jako klawisze specjalne – wklejamy tekst w całości.
    await user.click(encrypt.getByLabelText('Tekst'))
    await user.paste(PAYLOAD)
    await user.click(encrypt.getByRole('button', { name: 'Szyfruj' }))
    await encrypt.findByRole('table')

    const decrypt = within(screen.getByRole('form', { name: 'Deszyfrowanie' }))
    await user.click(decrypt.getByRole('button', { name: 'Odszyfruj' }))
    expect((await decrypt.findByText(PAYLOAD, { selector: 'output' })).textContent).toBe(PAYLOAD)
    expect(decrypt.getAllByRole('cell').some((cell) => cell.textContent === '<')).toBe(true)
    expect(document.querySelector('img')).toBeNull()
    expect((window as { __radhXss?: number }).__radhXss).toBeUndefined()
  })
})

describe('G15: tokeny tylko w karcie', () => {
  it('poświadczenie sesji DH trafia do sessionStorage, nigdy do localStorage', async () => {
    const user = userEvent.setup()
    handlers['POST /api/v2/dh/sessions'] = () =>
      Promise.resolve(json({ session: { ...classicSession('completed'), status: 'created',
        participants: { alice: 'waiting', bob: 'waiting' }, messages: [], terminal_at: null },
      session_token: token }, 201))
    handlers[`POST ${sessionUrl}/start`] = () =>
      Promise.resolve(json({ ...classicSession('completed'), status: 'running',
        participants: { alice: 'waiting', bob: 'waiting' }, messages: [], terminal_at: null }))
    render(<DhExchange />)
    await waitFor(() => expect(calls('GET', '/api/v2/dh/nodes')).toBeGreaterThan(0))

    await user.click(screen.getByRole('button', { name: 'Rozpocznij sesję' }))
    await waitFor(() => expect(calls('POST', `${sessionUrl}/start`)).toBe(1))
    expect(currentCredential()?.token).toBe(token)
    expect(localStorage.length).toBe(0)
    expect(JSON.stringify({ ...localStorage })).not.toContain(token)
  })
})