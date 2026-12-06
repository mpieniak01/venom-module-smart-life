# Adapter pojedynczej klatki C500 Pro

Smart Life uruchamia adapter jako proces potomny dopiero po zdarzeniu kamery.
Program nawiązuje pojedynczą sesję Xiaomi MISS/CS2, pobiera klatkę kluczową HEVC
bezpośrednio z LAN i przekazuje ją przez standardowe wyjście. Po zakończeniu zamyka
sesję. Smart Life przekazuje dane do FFmpeg przez potok, dekoduje JPEG i trzyma go
w pamięci do wyświetlenia i analizy. Na tej ścieżce nie ma serwera RTSP ani otwartego
portu. Home Assistant nadal dostarcza zdarzenie `Key Area Human`.

Adapter jest przeznaczony dla modelu `chuangmi.camera.061a03` na koncie w regionie
Europe. Korzysta z przypiętych bibliotek Xiaomi i HEVC z go2rtc v1.10.0.
Ustanowienie nowej sesji nadal wymaga dostępu do serwisu Xiaomi po klucze.
Do binarnej dystrybucji dołącz informację licencyjną MIT z [LICENSE-go2rtc](LICENSE-go2rtc).

## Budowanie

W tym katalogu uruchom `go test ./...` oraz
`CGO_ENABLED=0 go build -trimpath -o ~/.local/bin/venom-c500-snapshot .`
z Go 1.26 lub nowszym. FFmpeg działa w środowisku backendu jako osobny proces
dekodujący tylko odebraną klatkę.

## Podłączenie do Smart Life

Plik ustawień adaptera zawiera `host`, `device`, `user`, `token` i `region`.
Przechowuj go lokalnie z uprawnieniami `0600`. `token` jest tokenem sesji Xiaomi,
a `region` dla tego adaptera ma wartość `de`. Nie umieszczaj pliku w Git.

W istniejącym obiekcie `camera_analysis` zachowaj `event_entity_id`.
Ustaw `snapshot_executable` i `snapshot_config` na bezwzględne ścieżki.
Możesz ustawić `ffmpeg_executable`, jeśli FFmpeg jest poza ścieżką programu.
Wariant z `rtsp_url` jest nadal obsługiwany dla istniejących konfiguracji.
Każdy wpis kamery wybiera jedno źródło obrazu.
