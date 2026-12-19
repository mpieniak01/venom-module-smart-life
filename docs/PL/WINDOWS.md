# Smart Life — synchronizacja telefonu sterowana przez Venoma

Stan lokalnego wdrożenia z 19 grudnia 2026 r. Dotyczy profilu dev w Ubuntu-Venom, użytkownika ubuntu i sparowanego telefonu Xiaomi.

## Zasada działania

Harmonogram należy do cyklu życia modułu Smart Life w API Venoma. Nie instalujemy timera w Windows, crona ani osobnej usługi synchronizacji. Zamknięcie karty przeglądarki nie zatrzymuje API.

1. Przy starcie moduł wymaga aktywnego Smart Life i włączonej funkcji Aktywność użytkownika (`VENOM_SMART_HOME_ACTIVITY_ENABLED=1`), dystrybucji Ubuntu-Venom, istniejącej bazy dev, pliku `phone-wifi.enabled` obok bazy i zgody na zapis w profilu. Blokada systemowa na `phone-wifi.lock` dopuszcza jednego właściciela. Sam plik może pozostać po zatrzymaniu.
2. Przed odczytem API sprawdza własny lokalny punkt `http://127.0.0.1:8800/healthz`. Czeka na odpowiedź Venom Core ze stanem ok. Ponawia sprawdzenie po 15 sekundach. Po osiągnięciu gotowości wykonuje odczyt, potem co 15 minut, bez nakładania prób.
3. WSL uruchamia jednorazowo Windows PowerShell w trybie ukrytym z katalogu Windows. Skrypt `Sync-HeartRate.ps1` sprawdza sieć domową, parowanie i tożsamość telefonu. Korzysta z ADB, mDNS i w razie potrzeby Find-Phone.py. Zwraca dane przez potok do procesu, który go uruchomił. Limit oczekiwania na czytnik wynosi 120 sekund.
4. Smart Life importuje zdarzenia ekranu, migawkę Health Pilot, dostępne archiwa Xiaomi i logi Mi Fitness. Zachowuje dotychczasowe identyfikatory źródeł i procedury pomijania duplikatów. Nie czyści bazy przy braku telefonu. Raport trafia do `heart-rate-status.json` w WSL. Czytnik Windows nie wywołuje wsl.exe ani nie odwołuje się do udziałów sieciowych WSL.

## Co się dzieje, gdy gram

| Stan | Skutek |
|---|---|
| Wyłączona dystrybucja | Nie ma procesu inicjującego odczyt. Windows nie ma zadania, które mogłoby wznowić dystrybucję. |
| WSL aktywny, API wyłączone lub moduł wyłączony | Brak nowych odczytów ADB. Ostatni raport pozostaje bez zmian. |
| API w trakcie startu | Odczyt czeka na gotowość. |
| Brak telefonu albo inna sieć | Stan offline, ponowienie w kolejnym cyklu. Poza zapisaną siecią domową czytnik kończy pracę przed wywołaniem ADB. |
| Nieznany telefon lub awaria czytnika | Stan error. Nie importujemy danych z obcego urządzenia. |
| Powrót API | Odczyt dostępnej historii po osiągnięciu gotowości. Brak kolejki odtwarzającej każdy pominięty kwadrans. |
| Zamknięcie w trakcie odczytu | Harmonogram jest anulowany. Rozpoczęta transakcja importu może się zakończyć. Następny odczyt ponownie sprawdzi dostępne rekordy. |

Aby wstrzymać pobieranie, wystarczy zatrzymać API. Samo wyłączenie panelu WWW nie wystarcza. Wyłączenie całej dystrybucji zatrzyma też pozostałe procesy Linuksa. Inne aplikacje Windows, otwarte katalogi WSL lub polecenia zarządzające mogą niezależnie uruchomić dystrybucję.

### Zakres historii

Health Pilot udostępnia ostatnie 72 godziny, importer zdarzeń ekranu uwzględnia 26 godzin, a dostępność logów Mi Fitness zależy od ich rotacji. Przerwa dłuższa od tych okien może spowodować luki w nowych danych. Starsze zapisane pomiary pozostają w bazie. Dostępne archiwa można importować przez xiaomi-inbox. Zegarek musi wcześniej przekazać dane do telefonu.

## Jak sprawdzić, czy pomiary dotarły

Otwórz **Smart Life → Aktywność użytkownika**. Porównaj godzinę ostatniej próby z godziną ostatniej próbki na wybranej karcie. Świeży raport potwierdza próbę odczytu. Zegarek mógł jeszcze nie przekazać nowego pomiaru do Mi Fitness.

| Co widzisz | Co to oznacza i co sprawdzić |
|---|---|
| `ok`, dodano 0 | Import Mi Fitness zakończył się pomyślnie. Próbki mogły już być w bazie. Sprawdź liczbę próbek i konfliktów oraz wybrany zakres i źródło. |
| `ok`, brakuje części danych | Źródła są importowane oddzielnie. Sprawdź wynik Health Pilot i archiwum. W raporcie `pilot: partial` oznacza częściowy import, a `inbox: idle` brak pasującego pliku CSV do przetworzenia. |
| `offline` | Sprawdź domowe Wi-Fi i debugowanie bezprzewodowe na Xiaomi. Po zmianie IP czytnik próbuje odnaleźć telefon przez mDNS i pamięć sąsiadów Windows. Poczekaj na następny cykl. |
| `error` | Sprawdź parowanie ADB, tożsamość telefonu i zgodność wersji czytnika z API. Błąd może wystąpić po zapisaniu danych z innego źródła. Nie cofaj bazy. |
| Stary raport po przerwie | Po 35 minutach bez aktualizacji panel ostrzega o wieku raportu. Przy zatrzymanym API jest to spodziewane. Po uruchomieniu sprawdź, czy zmieniła się godzina próby. |

Jeżeli brakuje konkretnego pomiaru z zegarka, zsynchronizuj zegarek z Mi Fitness i sprawdź tę samą godzinę po kolejnym odczycie. Dla tętna importer pomija powtórzenia i konflikty w tej samej sekundzie UTC. Nie uruchamiaj drugiego harmonogramu USB.

Przy działającym WSL szczegóły ostatniej próby znajdziesz w `data/modules/dev/smart_home/heart-rate-status.json` w katalogu Venoma. Pole `time` zawiera czas próby w UTC. Przy stanie `ok` pole `counts` zawiera m.in. liczbę próbek (`samples`), nowych wpisów (`added`) i konfliktów (`conflicts`). Wynik importu zdarzeń ekranu (`counts.screen`) sprawdzisz bezpośrednio w pliku. Przy `offline` i `error` pole `counts` ma wartość `null`.

## Instalacja i wyłączenie

W Windows użyj skryptów z tego samego wydania co backend. Przy pierwszym parowaniu wykonaj instrukcję z CONFIGURATION.md. Przy migracji zachowaj pliki tożsamości i ustawień sieci, wyłącz dawne harmonogramy, zaktualizuj czytnik przez Enable-HeartRateWifi.ps1 i sprawdź stan. Nie uruchamiaj starszej wersji czytnika z nowym backendem. Nie zapisuj surowego wyjścia czytnika do plików lub logów.

W już działającym Ubuntu-Venom w katalogu /home/ubuntu/venom wykonaj poniższe polecenia przed uruchomieniem API.

```bash
dir=data/modules/dev/smart_home
test -f "$dir/activity.sqlite3" && touch "$dir/phone-wifi.enabled"
```

Aby wyłączyć integrację, zmień nazwę znacznika na `phone-wifi.disabled`. Aby ponownie ją włączyć, przywróć nazwę `phone-wifi.enabled` i uruchom ponownie API. Zmiana nie wymaga modyfikacji bazy ani ponownego parowania. Nie kasuj pliku blokady podczas pracy.

## Inwentaryzacja Windows po migracji

| Element | Stan i przeznaczenie |
|---|---|
| Venom-SmartLife-HeartRate-WiFi i USB | Usunięte z Harmonogramu zadań po zapisaniu kopii XML. |
| Venom.ActivitySync.Lan | Usunięty wpis HKCU Run i zarchiwizowany stary przekaźnik z portu LAN 8800 do 8899. |
| %LOCALAPPDATA%\Venom\SmartLifeUSB | Czytnik PowerShell, Find-Phone.py, biblioteka discovery i dane parowania. Bez programu uruchamianego co kwadrans. |
| adb.exe | Współdzielony serwer Android SDK na 127.0.0.1, port 5037. Może pozostać aktywny po odczycie. |
| Venom Smart Life go2rtc | Zadanie kamer pozostawione wyłączone. |
| WSLService i iphlpsvc | Współdzielone usługi systemowe Windows. Nie wymagają zmian. |
| Portproxy i wslrelay | Panel HTTP 3300, HTTPS 3443, odbiornik HTTPS 8899. Port 8800 pozostaje lokalny. Mechanizm ADB nie wymaga udostępniania tych portów. |
| venom-activity-sync.service | Osobny odbiornik HTTPS w WSL na 8899. Może działać przy wyłączonym API. Nie jest harmonogramem ADB. |
| Restore-VenomPhone.ps1 | Doraźne przywracanie przekierowań 3300, 3443 i 8899. Poza harmonogramem. |
| Zapora i port 8080 | Zachowano reguły prywatnej podsieci, w tym 8800 i dwie reguły 3300. Nie ustalono właściciela przekierowania 8080, pozostawiono je bez zmian. |

## Kontrola bez uruchamiania dystrybucji

W PowerShell z katalogu Windows wyświetl tylko uruchomione dystrybucje i lokalne ustawienia.

```powershell
wsl.exe --list --running --quiet
Get-ScheduledTask -TaskName 'Venom*' | Select-Object TaskName,State
Get-CimInstance Win32_StartupCommand | Where-Object Name -like 'Venom*' | Select-Object Name
Get-Service WSLService,iphlpsvc
netsh interface portproxy show v4tov4
Get-NetTCPConnection -State Listen | Where-Object LocalPort -in 3300,3443,8899,8800,5037,8080 | Select-Object LocalAddress,LocalPort,OwningProcess
```

Jeśli Ubuntu-Venom nie ma na liście, nie otwieraj ścieżek WSL ani terminala dystrybucji w celu sprawdzenia statusu. Przy aktywnym API sprawdź Smart Life → Aktywność użytkownika. Przy braku raportu sprawdź znacznik, gotowość API, dostępność interoperacyjności WSL, ADB i prywatną sieć. Plik last.json w Windows nie jest już aktualizowany.

### Kopie lokalne i wycofanie

Kopie definicji zadań, dawnego czytnika i przekaźnika znajdują się w `%LOCALAPPDATA%\Venom\backup-before-wsl-scheduler`. Kopia bazy sprzed migracji znajduje się w `~/.local/state/venom/smart-life-migration/activity-before.sqlite3`. Zawiera prywatne pomiary. Nie publikuj tych kopii.

W razie problemu wstrzymaj integrację znacznikiem i zatrzymaj API przed zmianą wersji czytnika. Nie przywracaj dawnego zadania równolegle z nowym harmonogramem. Przywrócenie starego wyzwalacza Windows ponownie umożliwiłoby budzenie WSL. Nie nadpisuj aktualnej bazy starszą kopią.
