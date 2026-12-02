# SpotiFlow — Segregator Playlist Spotify & Odkrywanie Muzyki

Lokalne narzędzie stworzone pod duże biblioteki (3000+ utworów): bez ręcznego przeklikiwania, z grupowaniem po nastrojach i energii, filtrowaniem niechcianych gatunków, czyszczeniem duplikatów, eksportem do CSV oraz odkrywaniem nowej muzyki z 30-sekundowym odsłuchem na miejscu.

## Najważniejsze funkcje

- ** Tryby grupowania:**
  - *Nastroje & Energia (Mood + Tempo)* — łączy BPM, podgatunki i wskazówki nastroju (nocny chill, adrenalina 130+ BPM, villain arc, miejski groove, serotonina, J-Pop/Anime, Polski klimat itd.).
  - *Gatunki (Klasyczne koszyki)* oraz *Auto-Klastry (TF-IDF)*.
- ** Wykluczanie gatunków:** gotowe przełączniki (np. Turbo Metal, Klasyka/OST filmowo-growa) oraz klikalne podpowiedzi tagów wyciągnięte bezpośrednio z Twoich playlist.
- ** Powtarzanie i limity:** opcjonalne przypisywanie utworu do kilku pasujących klimatów, próg minimalnej liczby utworów oraz limity maksymalnej liczby utworów lub czasu trwania (±5 min) z podziałem na części.
- ** Deduplikacja i eksport CSV:** automatyczne odfiltrowanie duplikatów (także między różnymi playlistami) oraz eksport każdej grupy do pliku `.csv` (`Wykonawca, Tytuł, Płyta, Rok wydania, Genre`).
- ** Odkrywanie muzyki:** wyszukiwanie świeżych utworów spoza biblioteki (z możliwością dokładania kolejnych paczek po 24 utwory bez powtórek) i 30s odsłuchem w mini-playerze.
- **Zero płatnych kluczy:** wzbogacanie gatunków i podglądów audio działa automatycznie na bazie **Deezer Public API** + **iTunes Search API**.

## Uruchomienie (Windows)

### Opcja 1: Dla każdego (`SpotiFlow.exe`)
Pobierz `SpotiFlow.exe` (np. z zakładki *Releases*) i kliknij dwukrotnie. Aplikacja uruchomi lokalny serwer pod adresem `http://127.0.0.1:8888` i automatycznie otworzy się w przeglądarce.
*(Nie zamykaj czarnego okna konsoli podczas korzystania z aplikacji — zamknięcie okna wyłącza serwer.)*

### Opcja 2: Z kodu źródłowego (Python)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py