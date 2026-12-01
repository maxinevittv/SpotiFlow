# SpotiFlow — Segregator Playlist Spotify & Odkrywanie Muzyki

Lokalne narzędzie stworzone pod ponad 3000+ utworów: zero ręcznego przeklikiwania, grupowanie tematyczne jednym kliknięciem, czyszczenie duplikatów oraz odkrywanie nowej muzyki z 30-sekundowym odsłuchem na miejscu.

## Szybki start

```powershell
.\.venv\Scripts\python.exe run.py
```

Aplikacja uruchomi się lokalnie pod adresem `http://127.0.0.1:8888` i automatycznie otworzy się w przeglądarce.

## Konfiguracja Spotify (2 minuty)

1. Otwórz [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) i utwórz aplikację (**Create app**). *(Wymagane konto Spotify Premium po zmianach Spotify API z 2026 r.)*
2. Jako **Redirect URI** podaj dokładnie:
   `http://127.0.0.1:8888/callback`
   *(Spotify nie akceptuje już `localhost` w Redirect URI).*
3. Zaznacz **Web API**, zapisz i skopiuj **Client ID**.
4. Wklej Client ID w ekranie powitalnym SpotiFlow i kliknij **Zapisz i Połącz ze Spotify**.

## Opcjonalnie: Last.fm API Key

W ustawieniach (**⚙️ Klucze API**) możesz dodać darmowy klucz z [Last.fm API](https://www.last.fm/api/account/create). Bez niego wszystko działa automatycznie na bazie **Deezer Public API** (gatunki, BPM, powiązani artyści i podglądy audio 30s), a klucz Last.fm dodatkowo wyostrza tagi nastrojów.
