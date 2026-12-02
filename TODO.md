# DotUI — TODO (v1)

Omarchy shell-plugin (`io.github.nordbergmikael.dotui`) för Spotify-uppspelning via lokal [Spotify Soloist](https://developer.spotify.com/documentation/soloist/reference) WebSocket och bläddring/sökning via Spotify Web API.

## Etapp 1 — Soloist WebSocket, bar-widget, Nu spelas & Kö

- [x] Skapa plugin-skelett, `manifest.json`, i18n (`en`/`sv`) och säker text-hantering (`PlainText` + `Sanitize`)
- [x] Bygg noll-beroende Python 3 Soloist WebSocket-brygga (`backend/dotui_bridge.py`) med auto-discovery och enhetstester
- [x] Bygg delad `Service.qml` för brygg-processen, live state och mjuk positionsinterpolering
- [x] Bygg kompakt bar-widget, `KeyboardPanel` och `ShellIpc` (`Panel.qml`)
- [x] Bygg panelvyer för Nu spelas, Kö och Soloist-status/setup (`NowPlayingHero`, `TrackRow`, `QueueView`, `SetupView`)
- [x] Lägg till systemd-mall, `install-dev`-skript, `README.md` och kör full Etapp 1-verifiering

## Etapp 2 — Spotify Web API & OAuth 2.0 PKCE

- [x] Implementera Spotify OAuth 2.0 PKCE-flöde (loopback `127.0.0.1`) med säker token-lagring (`~/.local/state/dotui/tokens.json`, `chmod 600`) och config (`~/.config/dotui/config.json`)
- [x] Implementera Spotify Web API-klient i `dotui_bridge.py` (spellistor via `/items`, sök med `limit=10` + paginering, gillade låtar, senast spelade, album, följda artister, drill-down) med storleks-/timeout-gränser och tester
- [x] Koppla Web API-state och metoder i `Service.qml` samt Client ID/inloggningsvy i `SetupView.qml`
- [x] Bygg `BrowseView.qml` med 4 flikar (Spellistor, Sök, Bibliotek, Kö), debouncad sökning, drill-down till artister/album/spellistor samt Spela / Lägg i kö

## Etapp 3 — Omarchy-polish, tangentbordsnavigering & slutverifiering

- [x] Komplettera full tangentbordsnavigering i alla vyer (`↑/↓/j/k`, `Tab` mellan flikar, `/` för sök, `Enter` spela, `q` lägg i kö, `Space` play/pause, `Esc` tillbaka/stäng)
- [x] Säkerhets- och regressionstester (markup-injektion i låt-/artist-/spellistenamn & tooltips, API-gränser, vertikal bar, språkbyte `en`/`sv` live)
- [x] Uppdatera `README.md` med slutlig dokumentation, skärmdump/översikt och installationsguide för `omarchy plugin add`
