# Adapter obrazu i ruchu C500 Pro

Smart Life uruchamia adapter jako proces potomny po zdarzeniu kamery, otwarciu podglądu lub poleceniu ruchu.
Program nawiązuje pojedynczą sesję Xiaomi MISS/CS2, pobiera klatkę kluczową HEVC
bezpośrednio z LAN i przekazuje ją przez standardowe wyjście. Po zakończeniu zamyka
sesję. Smart Life przekazuje dane do FFmpeg przez potok, dekoduje JPEG i trzyma go
w pamięci do wyświetlenia i analizy. Home Assistant nadal dostarcza zdarzenie `Key Area Human`.

Podgląd otwiera sesję LAN na czas wyświetlania. W trakcie podglądu Smart Life korzysta z tej samej sesji do przechwycenia klatki dla Gemmy i sterowania strzałkami. Poza podglądem każde polecenie ruchu otwiera krótką sesję. Adapter działa bez serwera RTSP.

Adapter jest przeznaczony dla modelu `chuangmi.camera.061a03` na koncie w regionie
Europe. Korzysta z przypiętych bibliotek Xiaomi i HEVC z go2rtc v1.10.0.
Ustanowienie nowej sesji nadal wymaga dostępu do serwisu Xiaomi po klucze.
Do binarnej dystrybucji dołącz informację licencyjną MIT z [LICENSE-go2rtc](LICENSE-go2rtc).

## Instalacja na Linux x86-64 i WSL

Archiwum `c500-snapshot-linux-amd64.tar.gz` i jego sumę SHA-256 znajdziesz w [wydaniu Smart Life 0.5.0](https://github.com/mpieniak01/venom-module-smart-life/releases/tag/v0.5.0). Pobierz oba pliki do pustego katalogu, a następnie zainstaluj adapter:

```bash
sha256sum -c c500-snapshot-linux-amd64.tar.gz.sha256
tar -xzf c500-snapshot-linux-amd64.tar.gz
install -D -m 755 venom-c500-snapshot "$HOME/.local/bin/venom-c500-snapshot"
```

## Budowanie

W tym katalogu uruchom `go test ./...` oraz
`CGO_ENABLED=0 go build -trimpath -o ~/.local/bin/venom-c500-snapshot .`
z Go 1.26 lub nowszym. Tryb podglądu i strzałki wymagają adaptera z wydania 0.5.0 lub nowszego. FFmpeg dekoduje obraz jako proces potomny backendu.

## Podłączenie do Smart Life

Plik ustawień adaptera zawiera `host`, `device`, `user`, `token` i `region`.
Przechowuj go lokalnie z uprawnieniami `0600`. `token` jest tokenem sesji Xiaomi,
a `region` dla tego adaptera ma wartość `de`. Nie umieszczaj pliku w Git.

W istniejącym obiekcie `camera_analysis` zachowaj `event_entity_id`.
Ustaw `snapshot_executable` i `snapshot_config` na bezwzględne ścieżki.
Dla podglądu na żywo i strzałek dodaj `"live_view": true`. Możesz ustawić `ffmpeg_executable`, jeśli FFmpeg jest poza ścieżką programu.
Wariant z `rtsp_url` jest nadal obsługiwany dla istniejących konfiguracji.
Każdy wpis kamery wybiera jedno źródło obrazu.
