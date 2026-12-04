# SpotiFlow — porządek w playlistach Spotify i odkrywanie nowej muzyki

SpotiFlow to program, który uruchamiasz **u siebie na komputerze**. Pobiera Twoje playlisty ze Spotify (nawet kilka tysięcy utworów), sprawdza gatunki, tempo i nastrój każdego utworu, a potem **układa z nich nowe, spójne tematycznie playlisty** — np. osobno „spokojne i smutne", „adrenalina na siłownię", „japońskie", „klasyka". Gotowe playlisty jednym kliknięciem zapisuje na Twoim koncie Spotify. Potrafi też znaleźć **nowe piosenki w klimacie wybranej playlisty**, wyjaśnić, **dlaczego część utworów została odrzucona**, i pokazać **statystyki Twojej biblioteki** (czas muzyki, nastroje, dekady, kraje wykonawców, duplikaty między playlistami).

> **Skrót dla niecierpliwych:** zainstaluj → utwórz własną „aplikację" na stronie Spotify (5 min) → zaloguj się → zaznacz playlisty → kliknij **Analizuj**. Wszystko poza tym (klucz OpenRouter, pliki Exportify) jest opcjonalne, ale **mocno poprawia wyniki** — opisane niżej.

---

## Spis treści

1. [Czego potrzebujesz](#1-czego-potrzebujesz)
2. [Instalacja](#2-instalacja-windows)
3. [Konfiguracja krok po kroku](#3-konfiguracja-krok-po-kroku)
   - [A. Połączenie ze Spotify (obowiązkowe)](#a-połączenie-ze-spotify-obowiązkowe)
   - [B. Pliki z Exportify (zalecane, za darmo)](#b-pliki-z-exportify-zalecane-za-darmo)
   - [C. Model AI przez OpenRouter (zalecane, grosze)](#c-model-ai-przez-openrouter-zalecane-grosze)
4. [Jak tego używać](#4-jak-tego-używać)
5. [Jak korzystać najoptymalniej](#5-jak-korzystać-najoptymalniej)
6. [Co oznaczają opcje i tryby](#6-co-oznaczają-opcje-i-tryby)
7. [Prywatność i koszty](#7-prywatność-i-koszty)
8. [Kiedy coś nie działa](#8-kiedy-coś-nie-działa)
9. [Dla zaawansowanych](#9-dla-zaawansowanych)

---

## 1. Czego potrzebujesz

| Co | Obowiązkowe? | Uwagi |
|---|---|---|
| Komputer z **Windows** | tak | Program działa lokalnie, w przeglądarce. |
| Konto **Spotify Premium** | tak | Od 2026 r. Spotify wymaga Premium, żeby tworzyć własną integrację (aplikację deweloperską). Zwykłe konto darmowe nie wystarczy. |
| ok. 15 minut | — | Jednorazowa konfiguracja. |
| Pliki **CSV z Exportify** | nie, ale warto | Dokładne gatunki, tempo i „nastrój" z samego Spotify. Darmowe. |
| Konto **OpenRouter** (klucz API) | nie, ale warto | Model AI ocenia, *o czym* jest piosenka (smutny tekst na wesołym bicie), i wymyśla nazwy playlist. Cała biblioteka to rząd 1–10 groszy do kilkunastu centów (zależnie od modelu). |

Nie musisz umieć programować. Wszystkie polecenia poniżej da się skopiować i wkleić.

---

## 2. Instalacja (Windows)

### Sposób 1 — plik `SpotiFlow.exe` (najprościej)
Jeśli ktoś udostępnił Ci gotowy `SpotiFlow.exe` (np. w zakładce *Releases* na GitHubie): pobierz go, kliknij dwukrotnie i gotowe. Otworzy się czarne okno konsoli i przeglądarka z programem pod adresem `http://127.0.0.1:8888`.
**Nie zamykaj czarnego okna**, dopóki korzystasz z programu — jego zamknięcie wyłącza SpotiFlow.

### Sposób 2 — z kodu źródłowego (jedno kliknięcie po przygotowaniu)
1. **Zainstaluj Pythona 3.12 lub nowszego** ze strony [python.org/downloads](https://www.python.org/downloads/). Podczas instalacji **koniecznie zaznacz „Add python.exe to PATH"** (pole na dole pierwszego okna instalatora).
2. **Pobierz program:** na stronie projektu na GitHubie kliknij zielony przycisk **Code → Download ZIP**, a następnie **rozpakuj** ZIP w dowolne miejsce (np. na Pulpit).
3. W rozpakowanym folderze kliknij dwukrotnie **`Uruchom SpotiFlow.bat`**.
   - Za pierwszym razem potrwa to kilka minut: program sam przygotuje sobie środowisko i pobierze potrzebne dodatki. Kolejne uruchomienia trwają kilka sekund.
   - Gdy wszystko jest gotowe, otworzy się przeglądarka z programem. **Nie zamykaj czarnego okna**, dopóki korzystasz z programu.
   - Jeśli Windows pokaże ostrzeżenie „system Windows ochronił ten komputer", kliknij *Więcej informacji → Uruchom mimo to* (to zwykły plik tekstowy, który możesz otworzyć w Notatniku i sprawdzić).

*(Wariant ręczny dla zaawansowanych: `python -m venv .venv`, `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`, `.\.venv\Scripts\python.exe run.py`.)*

---

## 3. Konfiguracja krok po kroku

Wszystkie klucze wpisujesz w programie, w oknie **⚙️ Klucze API** (prawy górny róg). Zapisują się lokalnie w pliku `data/config.json` na Twoim komputerze.

### A. Połączenie ze Spotify (obowiązkowe)

Spotify wymaga, żebyś utworzył własną „aplikację" — to tylko formalność, która daje programowi pozwolenie na czytanie Twoich playlist.

1. Wejdź na **[developer.spotify.com/dashboard](https://developer.spotify.com/dashboard)** i zaloguj się swoim kontem Spotify (Premium).
2. Zaakceptuj regulamin dla deweloperów, jeśli zostaniesz o to poproszony.
3. Kliknij **Create app** i wypełnij:
   - **App name:** dowolnie, np. `SpotiFlow`
   - **App description:** dowolnie, np. `Moje playlisty`
   - **Redirect URI:** wpisz dokładnie `http://127.0.0.1:8888/callback` i kliknij **Add**. *(To musi być `127.0.0.1`, nie `localhost`. Program ma przycisk **Kopiuj** obok tego adresu.)*
   - **Which API/SDKs are you planning to use?** zaznacz **Web API**
   - zaznacz zgodę na warunki i kliknij **Save**.
4. Na stronie aplikacji otwórz **Settings** i skopiuj **Client ID** (ciąg liter i cyfr). *Client secret nie jest potrzebny.*
5. W SpotiFlow wklej Client ID w polu **Spotify Client ID** i kliknij **Zapisz i Połącz ze Spotify**.
6. Otworzy się strona Spotify z pytaniem o zgodę — kliknij **Zgadzam się**. Wrócisz do programu, już zalogowany.

> Jeśli używasz innego portu albo adresu, Redirect URI w programie i w panelu Spotify muszą być **identyczne** co do znaku.

### B. Pliki z Exportify (zalecane, za darmo)

**Po co?** Exportify to darmowe narzędzie, które eksportuje playlisty ze Spotify do plików CSV z **dokładnymi danymi o każdym utworze**: gatunki, tempo (BPM), a przede wszystkim *valence* (smutny ↔ wesoły), *energy*, taneczność, akustyczność, „instrumentalność", ilość mowy/rapu, głośność, tonację, popularność, wytwórnię i oznaczenie *explicit*. SpotiFlow wykorzystuje **wszystkie te kolumny** do układania playlist. Bez nich program zgaduje na podstawie nazw, tagów i zewnętrznych serwisów (Deezer, iTunes) — działa, ale mniej trafnie.

**Jak zdobyć pliki:**
1. Wejdź na **[exportify.app](https://exportify.app)** *(gdyby adres się zmienił, wyszukaj w internecie hasło „Exportify")* i zaloguj się przez Spotify.
2. Przy wybranej playlist kliknij **Export** (lub **Export All**, żeby pobrać wszystkie naraz). Dostaniesz pliki `.csv`.
3. W SpotiFlow na ekranie wyboru playlist kliknij **📂 Wgraj CSV z Exportify** i wskaż **jeden lub kilka** plików naraz. Program obsługuje pliki z przecinkami i ze średnikami (Excel po polsku).
4. Zobaczysz podsumowanie, ile utworów wczytano i ile miało pełne dane. To wystarczy zrobić **raz** (i ponownie, gdy dodasz do playlist dużo nowych utworów).

> **Najlepiej wgrywaj pliki prosto z Exportify, bez otwierania ich w Excelu.** Gdy plik został otwarty i zapisany w Excelu, bywa uszkodzony: wiersze lądują w jednej komórce, a utwory z kilkoma wykonawcami „rozlewają się" na kolejne kolumny. SpotiFlow potrafi takie pliki naprawić (rozpoznaje kolumny po nazwach, nie po pozycji, i skleja wykonawców z powrotem), ale oryginał jest zawsze pewniejszy.
> Wczytywane są **wszystkie** kolumny: gatunki, tempo, valence, energy, taneczność, akustyczność, instrumentalność, mowność, „na żywo", głośność, tonacja, tryb, metrum, popularność, explicit i wytwórnia. Pliki wyeksportowane ze SpotiFlow (**📥 Master CSV**) też można wczytać z powrotem.

*Ważne:* CSV uzupełnia dane utworów, które i tak są w Twoich playlistach. Nie dodaje nowych playlist do programu — te nadal pobierasz ze Spotify.

### C. Model AI przez OpenRouter (zalecane, grosze)

**Po co?** Dane ze Spotify opisują *brzmienie* — smutny tekst na skocznym bicie wyjdzie jako „wesoły". Model AI czyta tytuł i wykonawcę, zna piosenkę i ocenia jej *temat i ton*. Dzięki temu smutne piosenki nie lądują w „Serotoninie". Dodatkowo AI potrafi **wymyślać nazwy playlist w stylu Twoich obecnych playlist** i układać **otwarte grupy** (tryb *AI Moods*).

**Jak to ustawić:**
1. Załóż konto na **[openrouter.ai](https://openrouter.ai)**.
2. Doładuj konto (**Credits**) na małą kwotę — kilka dolarów wystarczy na bardzo długo.
3. Wejdź w **Keys → Create Key**, nadaj nazwę (np. `SpotiFlow`) i **skopiuj klucz** (zaczyna się od `sk-or-…`; widać go tylko raz). W ustawieniach klucza możesz też wpisać **limit kwoty** — to dodatkowe zabezpieczenie.
4. W SpotiFlow otwórz **⚙️ Klucze API** i uzupełnij:
   - **Klucz API:** wklejony klucz `sk-or-…`
   - **Adres API:** `https://openrouter.ai/api/v1` (domyślny — nie zmieniaj)
   - **Model:** nazwa modelu z OpenRouter, np. `z-ai/glm-5.3-flash` (bardzo tani, domyślny) lub Claude Haiku (lepiej zna mniej popularne utwory i lepiej wymyśla nazwy; dokładną nazwę skopiuj ze strony modelu na openrouter.ai/models).
5. Kliknij **Zapisz ustawienia**.

**Który model wybrać?** Im mocniejszy model, tym lepiej zna mniej popularne utwory i trafniej wymyśla nazwy; tańsze modele częściej odpowiadają „nie znam". Zacznij od taniego, a jeśli wyniki Cię nie zadowolą, zmień model w tym samym polu. Oceny zapisują się w pamięci podręcznej, więc za ten sam utwór nie płacisz dwa razy.

> Możesz użyć też innego dostawcy zgodnego z OpenAI (wpisz jego adres API) albo bezpośrednio API Anthropic (`https://api.anthropic.com`).

---

## 4. Jak tego używać

1. **Zaloguj się** (krok A) i wejdź w zakładkę **🗂️ Segregacja playlist**.
2. Kliknij **🔄 Odśwież listę**, żeby pobrać playlisty ze Spotify.
3. **Zaznacz playlisty**, które chcesz posegregować (przycisk **Zaznacz duże (100+)** ułatwia sprawę; można też zaznaczyć *Polubione*).
4. *(Zalecane)* Wgraj **CSV z Exportify** (krok B).
5. *(Opcjonalnie)* Wyklucz niechciane gatunki — klikając tagi pod listą albo wpisując własne (np. odrzucić cały metal, muzykę klasyczną, utwory dla dzieci, wulgarne).
6. Wybierz **tryb grupowania** (opis w [rozdziale 6](#6-co-oznaczają-opcje-i-tryby)) — na start zostaw **✨ AI Moods**, jeśli masz klucz OpenRouter, a w przeciwnym razie **🎭 Nastroje & Energia**.
7. Kliknij **🚀 Analizuj wybrane**. Pasek postępu pokaże, co się dzieje. Przy kilku tysiącach utworów może to potrwać kilka minut (tylko za pierwszym razem — później dużo szybciej).
8. **Przejrzyj wynik:** dostaniesz listę propozycji playlist. W każdej możesz:
   - ▶ odsłuchać 30 sekund utworu,
   - ✕ usunąć utwór z grupy,
   - 🚫 powiedzieć „ten utwór tu nie pasuje" (program zapamięta to na przyszłość; tylko w trybach *Nastroje* i *Gatunki*),
   - 🎲 wylosować inną nazwę playlisty,
   - **Odkryj podobne** — znaleźć nowe utwory w tym samym klimacie.
9. Przycisk **✨ Wymyśl nazwy** nadaje nazwy wszystkim playlistom naraz (wymaga klucza OpenRouter). **⚡ Przelicz układ natychmiast** układa grupy od nowa bez ponownego pobierania danych — użyj, gdy zmienisz liczbę playlist, limity albo wykluczenia.
10. **📥 Master CSV** zapisuje jeden plik ze **wszystkimi unikalnymi utworami** z analizy i pełnymi danymi (29 kolumn: Exportify, nasze oceny nastroju, źródło oceny, playlisty źródłowe). Każda playlista ma też własny przycisk eksportu CSV. Pliki otwierają się w Excelu (separator `;`) i można je wczytać z powrotem do SpotiFlow.
11. Zaznacz playlisty, które Ci się podobają, i kliknij **💾 Zapisz zaznaczone na Spotify**. Pojawią się na Twoim koncie (domyślnie jako prywatne).

### 🔍 Dlaczego odrzucone? (panel pod playlistami)

Pod propozycjami playlist jest panel z **każdym utworem, który nie trafił do żadnej playlisty**, razem z powodem:
wykluczony gatunkiem (którym), wynik poniżej progu, brak danych audio, utwór pominięty przez AI albo grupa zbyt mała.

- **Pasek pokrycia** pokazuje, jaki procent utworów ma dane audio z Exportify. Mało danych to najczęstsza przyczyna odrzuceń.
- **Filtry:** wg powodu (przyciski), wg artysty/tytułu oraz „tylko bez danych audio".
- **📥 Odrzucone CSV** eksportuje całą listę z powodami. **📥 Brakujące dane audio CSV** daje utwory, które warto wgrać przez Exportify.
- **Czułość progu** (suwak przy opcjach) obniża wymagany wynik. Pod panelem zobaczysz podgląd, ile utworów odzyskasz; zastosujesz to przyciskiem **⚡ Przelicz układ natychmiast**.
- **Reguła artysty:** jeśli większość utworów artysty trafiła do jednej playlisty, jego odrzucone utwory dołączają do niej automatycznie (można wyłączyć).
- **Ręczne przypisanie:** przy odrzuconym utworze wybierz **📌 Dodaj do grupy…**, a przyciskiem **👤 Artysta** dodasz do tej grupy wszystkie jego odrzucone utwory.

### 👯 Duplikaty i utwory-pomosty

Panel pod „Dlaczego odrzucone?" pokazuje utwory, które **powtarzają się w Twoich playlistach** (kilka playlist albo kilka kopii w jednej). Polubione utwory nie liczą się jako osobna playlista, bo prawie każdy utwór jest też polubiony.

- **📥 Duplikaty CSV:** Tytuł, Wykonawca, Liczba wystąpień, Liczba playlist, Playlisty, URI.
- **👯 Utwórz playlistę z pomostów:** zapisuje na Spotify playlistę z utworów obecnych w co najmniej 2, 3, 4 lub 5 playlistach (próg wybierasz sam). To dobry sposób, żeby przesłuchać „utwory łączące" Twoje gusta.
- SpotiFlow **niczego nie usuwa** z Twoich playlist.
- Do tego raportu zaznaczaj tylko playlisty źródłowe. Jeśli zaznaczysz też playlisty wcześniej stworzone przez SpotiFlow, każdy utwór wyjdzie jako „pomost".

### 📊 Audio DNA (statystyki biblioteki)

Panel na dole wyników. Liczy statystyki z unikalnych utworów wszystkich zaznaczonych playlist:

- **Czas muzyki** (np. „9 dni, 6 godz., 8 min ciągłego grania bez powtórek").
- **Nastrój (valence)** i **energia** w trzech przedziałach. Liczone tylko z utworów z danymi audio lub oceną AI, a panel pisze, z ilu utworów wynik pochodzi.
- **Wehikuł czasu:** rozkład wg dekad. To rok wydania *albumu*, więc składanki i reedycje zawyżają nowsze lata.
- **🌍 Skąd jest Twoja muzyka:** top 8 krajów wykonawców z flagami (patrz niżej).
- **Osobisty hymn:** utwory występujące w największej liczbie Twoich playlist.
- **Top 5 artystów** wg liczby unikalnych utworów.

**Kraje wykonawców.** Tagi gatunkowe prawie nigdy nie podają kraju, więc program pyta model AI o kraj pochodzenia **wykonawcy** (nie języka piosenki). Kliknij **🤖 Rozpoznaj kraje wykonawców (AI)**: jedno zapytanie obejmuje ok. 60 artystów, więc tysiąc wykonawców to kilkanaście–kilkadziesiąt zapytań i 1–2 minuty. Wymaga klucza z kroku C.
Wynik jest zapisywany na stałe i każdy artysta jest sprawdzany tylko raz; kolejne kliknięcia dopytują tylko nowych. Dla artystów, których AI nie rozpozna, program używa tagów (polski, japoński, koreański, francuski, niemiecki, latino).

**Zakładka ✨ Odkrywaj nową muzykę:** wybierz źródło inspiracji (zaznaczone playlisty albo Twoi najczęściej słuchani artyści) i kliknij **Szukaj nowych utworów**. Dostaniesz propozycje spoza Twojej biblioteki z 30-sekundowym odsłuchem. Po kliknięciu **Odkryj podobne** przy konkretnej grupie program bierze pod uwagę jej nastrój — smutna grupa nie dostanie wesołych propozycji.

**🗺️ Mapa nastrojów** (na dole wyników) pokazuje wszystkie utwory na planie: oś pozioma to nastrój (smutny → pogodny), pionowa to energia (spokojny → intensywny). Kolory to playlisty, duże kropki to „środek" każdej playlisty; kliknij nazwę playlisty w legendzie, żeby ją podświetlić. Wskaż kursorem utwór, żeby zobaczyć jego tytuł.

---

## 5. Jak korzystać najoptymalniej

**Najlepszy przepis (jakość + oszczędność):**
1. Wyeksportuj playlisty z **Exportify** i wgraj CSV — to daje największy skok jakości i nic nie kosztuje.
2. Dodaj **klucz OpenRouter** z tanim modelem.
3. Za pierwszym razem uruchom **Analizuj** na wszystkich playlistach, które Cię interesują (jedna duża analiza jest tańsza i szybsza niż wiele małych).
4. Potem dopracowuj wynik przyciskiem **⚡ Przelicz układ natychmiast** (zmiana liczby grup, limitów, wykluczeń) — **nie** klikaj za każdym razem Analizuj.

**Oszczędzanie czasu i pieniędzy:**
- Wyniki (gatunki, nastroje, oceny AI) **zapisują się na dysku** (`data/cache.db`). Każdy utwór jest oceniany tylko raz, więc kolejne analizy są szybkie i prawie darmowe.
- **Nie zaznaczaj „Odśwież cache"**, chyba że naprawdę chcesz wszystko pobrać i ocenić od nowa (np. po zmianie modelu AI na lepszy). Odświeżenie jest wolne i może spowodować blokadę ze strony Spotify.
- **„Pobierz też BPM"** jest wolniejsze. Jeśli wgrałeś CSV z Exportify, tempo już masz i ta opcja jest zbędna.
- Przycisk **⚡ Przelicz układ natychmiast** w trybie *AI Moods* wysyła do modelu nowe zapytanie (grosze) — w trybach offline (*Nastroje*, *Gatunki*, *Auto*) jest całkowicie bezpłatny.

**Lepsze wyniki grupowania:**
- Ustaw **Min. utworów** tak, by nie powstawały malutkie playlisty (np. 15–30). Mniejsze grupy wpadną do „Inne klimaty".
- Odznacz **„Powtarzaj utwory w pasujących klimatach"**, jeśli chcesz, żeby każdy utwór był tylko w jednej playliście; zaznacz, jeśli zależy Ci na pełniejszych playlistach.
- **Limity** (maks. utworów / maks. czasu) przydają się do playlist „na trening" itp. Po przekroczeniu limitu możesz podzielić playlistę na części (cz. 1, cz. 2…) albo przyciąć do najlepiej dopasowanych utworów.
- Gdy jakiś utwór ciągle trafia nie tam, gdzie trzeba, kliknij **🚫** — program zapamięta. Licznik zapamiętanych poprawek widać nad wynikami (**Wyczyść** je cofa).
- Wyklucz gatunki, których nie chcesz słuchać razem z resztą (osobne przełączniki: metal, klasyka, **OST z gier i filmów**, japońskie, polskie, elektronika, hip-hop, wulgarne, **nagrania koncertowe**, **skity i mówione wstawki**, świąteczne…). Przełączniki „wulgarne", „koncertowe" i „skity" korzystają z danych Exportify (explicit, liveness, speechiness), więc działają dla utworów z wgranego CSV.

**Jak program rozumie nastrój utworu** (warto wiedzieć, jeśli wynik Cię dziwi):
- Najpierw bierze dane ze Spotify z CSV (brzmienie: wesołe/smutne, energia).
- Jeśli masz klucz AI, dokłada ocenę *tematu* piosenki — i łączy obie oceny (temat ma lekką przewagę przy nastroju, brzmienie przy energii). Dlatego smutna piosenka na skocznym bicie wyląduje bliżej środka niż „na górze wesołych".
- Bez żadnych danych zgaduje po tytule, tagach i tempie (przybliżone).

**Muzyka klasyczna, OST i anime:** *Klasyka & Orkiestra* i *OST z gier i filmów* to osobne grupy. Muzyka z **anime** (openingi, ścieżki dźwiękowe, kompozytorzy tacy jak Sawano czy Hisaishi) trafia wyłącznie do grupy **japońskiej**, nie do klasyki ani OST.

---

## 6. Co oznaczają opcje i tryby

**Tryby grupowania**

| Tryb | Co robi | Kiedy użyć |
|---|---|---|
| **✨ AI Moods** | Program robi wstępny podział na drobne „mikro-nastroje", a model AI układa z nich **własne, otwarte playlisty z angielskimi nazwami w stylu Twoich playlist**. Wymaga klucza OpenRouter; bez niego automatycznie użyje trybu *Nastroje*. | Najciekawsze efekty i nazwy; zalecany start. |
| **🎭 Nastroje & Energia** | Gotowe „koszyki" nastrojów: nocny chill, adrenalina, mrok, miejski groove, serotonina, parkiet, akustycznie, soul/jazz, gitary, J-Pop, polski klimat, klasyka, OST, retro. Działa offline i bezpłatnie. | Przewidywalny, szybki podział; można go bezpłatnie przeliczać wielokrotnie. |
| **🏷️ Gatunki** | Klasyczne kubełki po gatunku (rock, metal, hip-hop, pop…). | Gdy zależy Ci na gatunkach, nie na nastroju. |
| **🤖 Auto-Klastry** | Matematyczne grupowanie podobnych utworów; liczbę grup ustawiasz sam. | Eksperymenty. |

**Pozostałe opcje**

| Opcja | Znaczenie |
|---|---|
| **Liczba playlist** | Ile grup ma powstać (dotyczy trybów *AI Moods* i *Auto*). |
| **Min. utworów** | Grupy mniejsze niż ta liczba trafiają do „Inne klimaty". |
| **Tylko playlisty tematyczne** | Pomija zbiorcze grupy „Różne / Inne / Brak tagów" i zostawia tylko spójne playlisty (pominięte utwory są policzone w komunikacie po analizie). |
| **Czułość progu** | Minimalny wynik dopasowania utworu do grupy (domyślnie 2.0). Niższy próg odzyskuje więcej odrzuconych utworów; w trybie *AI Moods* dociąga pominięte mikro-grupy. |
| **Reguła artysty** | Odrzucone utwory artysty dołączają do playlisty, w której jest większość jego utworów. |
| **Maks. utworów / Maks. czas** | Limit rozmiaru jednej playlisty. |
| **Po przekroczeniu limitu** | *Podziel na części* lub *Przytnij* do najlepiej dopasowanych. |
| **Pobierz też BPM** | Dociąga tempo z zewnętrznych serwisów (wolniej). Niepotrzebne po imporcie CSV. |
| **Odśwież cache** | Pobiera i ocenia wszystko od nowa (wolne; patrz wyżej). |
| **Playlisty publiczne** | Zapisane playlisty będą publiczne zamiast prywatnych. |

---

## 7. Prywatność i koszty

- Program działa **lokalnie** na Twoim komputerze. Dane (cache, ustawienia) leżą w folderze `data/`. Nie ma żadnego serwera pośredniczącego.
- Do Spotify, Deezera i iTunes wysyłane są zapytania o Twoje utwory (to ich oficjalne, publiczne usługi).
- Jeśli użyjesz AI (OpenRouter), do dostawcy trafiają wyłącznie: **tytuł, wykonawca, album, rok i gatunki** utworów (oraz — przy nazywaniu playlist — nazwy Twoich istniejących playlist i krótkie podsumowania grup). Przy rozpoznawaniu krajów do dostawcy trafia dodatkowo **nazwa wykonawcy i do 3 jego gatunków**. Nie wysyłamy tokenów logowania ani danych konta.
- **Plik `data/config.json` zawiera Twoje klucze.** Nie wysyłaj go nikomu, nie wrzucaj na GitHuba i nie dołączaj do zrzutów ekranu. (W repozytorium jest już wpisany do `.gitignore`.) Jeśli udostępnisz komuś folder programu, usuń z niego `config.json` i `cache.db`.
- **Koszty:** Spotify Premium (które i tak masz), Exportify i Deezer/iTunes są darmowe. OpenRouter jest opcjonalny i płatny „za użycie" — przy tanim modelu przetworzenie całej biblioteki kosztuje grosze, a ponowne analizy tych samych utworów nic nie kosztują.

---

## 8. Kiedy coś nie działa

| Objaw | Co zrobić |
|---|---|
| Okno Spotify pokazuje błąd *INVALID_CLIENT: Invalid redirect URI* | Adres w panelu Spotify musi być **identyczny** z adresem w programie: `http://127.0.0.1:8888/callback` (z `127.0.0.1`, nie `localhost`). Dopisz go w *Settings → Redirect URIs* aplikacji na developer.spotify.com i kliknij Save. |
| Błąd 429 / „Spotify ograniczyło zapytania" | Spotify tymczasowo wstrzymało zapytania (zdarza się przy pobieraniu bardzo wielu utworów). **Odczekaj kilka minut** (program podaje ile) i nie zaznaczaj „Odśwież cache". Jeśli masz już pobrane playlisty lub CSV, nic więcej nie trzeba. |
| Nie widzę niektórych utworów / playlist | Spotify od 2026 r. udostępnia utwory tylko z playlist, których jesteś **właścicielem lub współtwórcą**. Cudzą playlistę zapisz jako własną kopię albo dodaj utwory do swojej. |
| „Model nie zwrócił poprawnych ocen" / „Klucz API został odrzucony" | Sprawdź w ⚙️ Klucze API: klucz (cały, bez spacji), adres API i **dokładną nazwę modelu** (skopiowaną z openrouter.ai/models). Kod 402 = skończyły się środki na koncie OpenRouter. |
| Dużo utworów ma „brak oceny" / AI często odpowiada „nieznany" | Tańszy model nie zna tych utworów. Wgraj CSV z Exportify (daje dane niezależnie od modelu) albo wybierz mocniejszy model i uruchom analizę z „Odśwież cache". |
| Smutna piosenka wciąż wpada do wesołej grupy | Dodaj klucz AI i/lub CSV z Exportify; ewentualnie kliknij 🚫 przy utworze. W trybie *AI Moods* przycisk 🚫 nie jest dostępny — użyj ✕ albo trybu *Nastroje*. |
| Dużo utworów jest odrzuconych | Otwórz panel **🔍 Dlaczego odrzucone?** i sprawdź powody. Najczęściej brakuje danych audio (wgraj CSV z Exportify) albo próg jest za wysoki (obniż **Czułość progu**). Część „odrzuconych" to też po prostu duplikaty z kilku playlist. |
| Kraje wykonawców są „nieustalone" | Przycisk **🤖 Rozpoznaj kraje wykonawców (AI)** wymaga klucza z kroku C. Model zapisuje „nieustalone" dla artystów, których nie zna (np. kompilacje), i nie pyta o nich drugi raz. |
| Mapa nastrojów jest pusta lub „zbita" w środku | Utwory nie mają jeszcze oceny nastroju. Wgraj CSV z Exportify lub dodaj klucz AI i przeanalizuj ponownie. |
| Czarne okno znika od razu / `python` nie jest rozpoznawany | Zainstaluj Pythona od nowa i zaznacz **Add python.exe to PATH**, potem uruchom `Uruchom SpotiFlow.bat` ponownie. |
| Strona nie otwiera się sama | Wejdź ręcznie na `http://127.0.0.1:8888`. Jeśli port jest zajęty, zmień go w pliku `data/config.json` (`"port"`) i w Redirect URI. |
| Wgrałem CSV z Exportify i nic się nie zmieniło / dziwne dane | Wgraj plik ponownie (dane się aktualizują, nic nie dubluje). Jeśli plik był zapisany w Excelu, spróbuj pobrać go jeszcze raz z Exportify. |
| Chcę zacząć od zera | Zamknij program i usuń plik `data/cache.db` (zniknie pamięć podręczna ocen — ocenianie AI zacznie się od nowa i znów kosztuje grosze). |

---

## 9. Dla zaawansowanych

**Wykorzystywane dane z Exportify:** gatunki → tagi; *valence/energy* → nastrój; *acousticness* → grupy akustyczne i spokojne; *instrumentalness* (+ akustyczność, cisza) → klasyka; *speechiness* → rap/hip-hop; *danceability* → grupy taneczne i „serotonina"; *loudness, liveness, key/mode, time signature, popularity, explicit* → cechy w trybie Auto i opisy grup; **wytwórnia** (np. Nuclear Blast → metal, Aniplex/Lantis → anime, Deutsche Grammophon → klasyka, kilkadziesiąt innych) → dodatkowy sygnał stylu; *explicit* → przełącznik wykluczania „wulgarne".

**Dodatkowe zachowania:**
- Kolejność w grupie układa się „falą" energii (od spokojnych przez szczyt do wyciszenia), a ten sam artysta nie występuje dwa razy z rzędu.
- Zmiany w playliście na Spotify (także podmiana utworu przy tej samej liczbie) są wykrywane po `snapshot_id`.
- „Odkryj podobne" liczy średni nastrój grupy i odrzuca propozycje o wyraźnie innym nastroju.
- Gatunek albumu z Deezera dokłada informację tylko wtedy, gdy różni się od gatunku artysty.
- Pasek „Mapa nastrojów" rozmywa punkty proporcjonalnie do dokładności oceny (dane audio — prawie wcale, oceny AI i heurystyki — mocniej), by zaokrąglone wartości nie układały się w siatkę.

**Zmienne środowiskowe (plik `.env` w głównym folderze, opcjonalnie):** `SPOTIFY_CLIENT_ID`, `SPOTIFY_REDIRECT_URI`, `LASTFM_API_KEY`, `LLM_API_KEY` (lub `OPENROUTER_API_KEY`), `LLM_BASE_URL`, `LLM_MODEL`, `PORT`. Ustawienia z `data/config.json` mają pierwszeństwo.

**Struktura:** `app/` (FastAPI: `main.py`, `clustering.py`, `mood.py`, `enrichment.py`, `discovery.py`, `spotify.py`, `db.py`, `insights.py`, `regions.py`), `static/` (interfejs), `data/` (cache i ustawienia), `tests/`.

**Statystyki i kraje:** `app/insights.py` liczy Audio DNA i duplikaty z surowych wierszy bazy (bez sieci), a `app/regions.py` rozpoznaje kraj wykonawcy przez LLM i zapisuje go w tabeli `artist_region` w `data/cache.db`. Endpointy: `POST /api/insights` i `POST /api/insights/countries`.

**Testy:** `.\.venv\Scripts\python.exe -m pytest -q`

**Zbudowanie `SpotiFlow.exe`:** `pyinstaller` z dołączonym katalogiem `static` (zasoby są wtedy czytane z `_MEIPASS`, a dane zapisywane obok pliku `.exe`).
