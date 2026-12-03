// Teksty prowadzące użytkownika (#126): baner bety z zasadami (G25) i ramka „Cel i start”
// każdej zakładki. Wszystkie teksty dydaktyczne zakładek są w jednym miejscu, żeby łatwo
// było je poprawić merytorycznie. Zasady bety pochodzą z docs/product/public-beta-plan.md.

export const REPOSITORY_URL = 'https://github.com/lukasz-strama/radh'
// Publiczny kanał błędów i sugestii bety (public-beta-plan.md, sekcja 8).
const ISSUES_URL = `${REPOSITORY_URL}/issues/new`

export type GuideTab = 'rsa' | 'dh' | 'rsadh'

const INTRO: Record<GuideTab, { goal: string; start: string }> = {
  rsa: {
    goal:
      'Zobaczyć, skąd biorą się klucze RSA i jak wiadomość przechodzi przez szyfrowanie ' +
      'kluczem publicznym i deszyfrowanie kluczem prywatnym.',
    start:
      'Kliknij „Generuj klucze” (albo najpierw „Losuj parametry”), potem „Użyj klucza ' +
      'publicznego” i „Użyj klucza prywatnego”, a następnie zaszyfruj i odszyfruj liczbę lub tekst.',
  },
  dh: {
    goal:
      'Zobaczyć, jak Alice i Bob uzgadniają wspólny sekret przez jawny kanał i dlaczego bez ' +
      'uwierzytelnienia Mallory może wpiąć się w środek wymiany.',
    start:
      'Zaznacz „Pokaż edukacyjnie wspólne sekrety”, wybierz „Zwykła wymiana” i kliknij ' +
      '„Rozpocznij sesję”. Potem kliknij Reset i powtórz z „Atak MITM”.',
  },
  rsadh: {
    goal:
      'Zobaczyć, jak podpisy RSA pozwalają Alice i Bobowi wykryć podmianę wartości DH, której ' +
      'w zwykłej wymianie nie widać.',
    start:
      'Zaznacz „Pokaż edukacyjnie wspólne sekrety” i uruchom „Podpisaną wymianę”. Potem kliknij ' +
      'Reset, uruchom „Podpisaną wymianę + MITM” i porównaj wyniki.',
  },
}

// Cel eksperymentu i punkt startowy – na górze każdej zakładki.
export function TabIntro({ tab }: { tab: GuideTab }) {
  const { goal, start } = INTRO[tab]
  return (
    <section className="intro" aria-label="Cel i start">
      <p>
        <strong>Cel:</strong> {goal}
      </p>
      <p>
        <strong>Start:</strong> {start}
      </p>
    </section>
  )
}

// Stały baner bety (G25): ostrzeżenie bez obietnicy bezpieczeństwa, zasady bety i retencji
// do rozwinięcia oraz kanał zgłoszeń.
export function BetaBanner() {
  return (
    <aside className="beta-banner" aria-label="Wersja beta">
      <p className="beta-banner-line">
        <span>
          <strong>Wersja beta</strong> · edukacyjne, 32-bitowe, nie do rzeczywistych danych.
        </span>
        <a href={ISSUES_URL} target="_blank" rel="noreferrer">
          Zgłoś błąd
        </a>
      </p>
      <details className="beta-rules">
        <summary>Zasady bety i prywatność</summary>
        <ul>
          <li>
            RSA i DH w tej aplikacji niczego nie chronią: klucze mają 32 bity, a RSA nie ma
            paddingu. Nie wpisuj prawdziwych danych ani haseł.
          </li>
          <li>
            Aplikacja nie ma kont ani bazy danych. Sesje istnieją tylko w pamięci serwera i znikają
            po wygaśnięciu, Resecie albo restarcie.
          </li>
          <li>
            Poświadczenie sesji jest tylko w tej karcie przeglądarki i ważne tylko przez czas życia
            sesji.
          </li>
          <li>
            Logi operacyjne nie zawierają tokenów, treści żądań ani kluczy i są przechowywane do
            7 dni.
          </li>
          <li>
            Beta działa w ogłoszonych godzinach, bez gwarancji dostępności. Wdrożenie nowej wersji
            kończy aktywne sesje.
          </li>
        </ul>
        <p>
          Błędy i sugestie zgłaszaj w{' '}
          <a href={ISSUES_URL} target="_blank" rel="noreferrer">
            GitHub Issues
          </a>
          . Nie umieszczaj w zgłoszeniu tokenów sesji, danych osobowych ani szczegółów
          niezałatanej podatności.
        </p>
      </details>
    </aside>
  )
}