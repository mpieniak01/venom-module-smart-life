# Venom Smart Life

[English](README.md) · [Uruchomienie](#uruchomienie) · [Pełna instrukcja konfiguracji](docs/PL/CONFIGURATION.md)

Otwórz `/smart-life` w Venomie, żeby sterować urządzeniami, sprawdzić aktywność i pogodę lub wybrać film. W Czacie 2.0 znajdziesz też **Pilot** pod adresem `/chat2/pilot`. Dostępność zakładek zależy od konfiguracji.

Zrzuty pochodzą z lokalnej instalacji Venoma z 16 grudnia 2026 r. Wykresy aktywności pokazują dane przykładowe. Kliknij obraz, aby go powiększyć.

## Smart Home

[![Regulacja oświetlenia i pilot TV](docs/assets/home-pl.jpeg)](docs/assets/home-pl.jpeg)

| Zakładka | Co możesz zrobić |
| --- | --- |
| **Urządzenia** | Ustaw światło, użyj pilota TV lub kliknij nazwę urządzenia, żeby zobaczyć szczegóły. Sterowanie kamerą i podgląd zależą od integracji. |
| **Historia domu** | Wybierz urządzenie i okres 24 godzin lub 7 dni. Przerwy na wykresie oznaczają brak odczytów. |
| **Sceny** | Zastosuj zapisane ustawienia kilku urządzeń lub uruchom scenę Home Assistanta. Zobacz [przykłady oświetlenia](examples/daily-lighting.venom.example.json). |
| **Automatyzacje** | Sprawdź, co uruchomiło scenę i czy urządzenie potwierdziło zmianę. Nowe reguły są wyłączone. Po włączeniu działają także przy zamkniętym panelu. |

**Oczyszczacz powietrza.** Włącz urządzenie i wybierz tryb **Ręczny**. W obsługiwanych modelach suwak ustawia poziom od 0 do 14. RPM pokazuje zmierzone obroty wentylatora. W historii sprawdzisz zmiany stężenia PM2.5.

**Vision i obrót kamery.** W podglądzie Xiaomi w Smart Life lub Pilocie naciśnij **Vision**, żeby zobaczyć obiekty rozpoznane na bieżących klatkach. Na PC podgląd kamery USB również obsługuje Vision. Rozpoznawanie wymaga włączonego modułu Vision w Venomie.

Smart Life pokazuje oddzielnie potwierdzoną dostępność, stan włączenia i aktualny obraz. Aktywne podglądy Xiaomi są współdzielone z Vision i dostępne w obu panelach. USB i Quest korzystają z podglądów dostawców udostępnianych przez moduł Vision. Obraz z Questa pojawia się tutaj po jawnym udostępnieniu go operatorowi w aplikacji na goglach. Prywatne kody udostępnienia pozostają w autoryzowanym widoku Vision. Zamknięcie panelu odłącza odbiorcę bez zatrzymywania wspólnego podglądu.

**Sterowanie kamerami i czujnikami.** Karty Smart Life pozwalają zarządzać przechwytywaniem Xiaomi i USB. Sekcja **Pomiary Quest** umożliwia oddzielne wstrzymanie i wznowienie RGB, natywnej głębi i pozy po zgodzie operatora w skanerze gogli. Gogle potwierdzają zmiany przez wspólnego dostawcę Vision. Zgodne moduły Rider-Pi i Loona udostępniają również sterowanie kamerami. Rider korzysta z potoku Pi, Loona wymaga zatrzymanej rezerwacji pilota i potwierdzonych ustawień prywatności. Wyłączenie kamery lub mikrofonu Loony zamyka sesję mediów. Włączenie dostępu nie otwiera automatycznie podglądu. Przy braku potwierdzenia panel pokazuje stan nieznany lub niedostępny.

Śledzenie działa w podglądzie Xiaomi. Najpierw wyłącz patrol i śledzenie człowieka w kamerze. Pod obrazem wybierz numer obiektu z wynikiem od 60%. Kamera podąża za wybranym celem, dopóki podgląd jest widoczny. Do korekty potrzebne są dwie kolejne pozycje poza strefą centralną wskazujące ten sam kierunek. Słaby wynik rozpoznania wstrzymuje obrót. Panel pokazuje stan śledzenia i licznik kroków.

Po każdym kroku sterownik przez 0,6 s czeka na stabilizację obrazu. Kolejne kroki wysyła najwyżej raz na 1,2 s i do 20 razy na wybór. Przycisk **STOP**, ręczne sterowanie, utrata celu lub obrazu i opuszczenie podglądu przerywają śledzenie. Trwający krok może się dokończyć. Po nałożeniu się dwóch podobnych obiektów Vision może utracić ich identyfikatory. Aby wznowić śledzenie, ponownie wybierz cel.

**Reguły Vision.** Po skonfigurowaniu zaufanego dostawcy Vision z prywatnym tokenem serwera i opcją `--automation` wybierz źródło przy zmianie stanu. `vision.person` oznacza obecność człowieka, `vision.motion` ruch obiektu, a `vision.objects` liczbę obiektów. Uwzględniane są wykrycia z wynikiem od 0,6. Każdy sygnał wymaga dwóch kolejnych zgodnych próbek i wygasa po 2,5 s. Brak danych oznacza stan nieznany. Podgląd w panelu i odtwarzanie pliku nie wyzwalają tych reguł.

Model semantyczny Vision udostępnia też 14 kategorii, np. krzesło i butelkę. Wybierz wartość tak/nie dla obecności lub liczbę całkowitą od 0 do 64 dla liczby obiektów. Z katalogu Vision uruchom dostawcę Xiaomi poleceniem `python -m scripts.provider xiaomi --entity switch.cam --automation`. Zastąp przykładowy identyfikator właściwym identyfikatorem kamery. Token pozostaje w środowisku zaufanego dostawcy.

## Aktywność użytkownika

[![Kroki i dystans przez siedem dni na danych przykładowych](docs/assets/activity-pl.jpeg)](docs/assets/activity-pl.jpeg)

Wybierz zakres czasu i źródło. Porównaj dzienną liczbę kroków i dystans, a niżej sprawdź sen, tętno, SpO₂, kalorie i ukończone treningi. Filtr źródła pozwala oddzielić synchronizację telefonu od archiwum Mi Fitness. Zanim porównasz dzisiejszy wynik z pełną dobą, sprawdź godzinę ostatniego pomiaru.

**Synchronizacja telefonu przez Wi-Fi w profilu dev.** Po [konfiguracji czytnika i włączeniu harmonogramu](docs/PL/WINDOWS.md) Smart Life pobiera dane po osiągnięciu gotowości API, a potem co 15 minut. Zamknięcie karty nie zatrzymuje synchronizacji. Zatrzymanie API wstrzymuje odczyty. Windows nie uruchamia w tym celu WSL. Po powrocie Venom uzupełnia dostępne pomiary bez powielania zapisów. Health Pilot udostępnia 72 godziny historii, a zdarzenia ekranu obejmują 26 godzin. Dłuższa przerwa może pozostawić luki.

## Warunki zewnętrzne

[![Pogoda i długość dnia na warszawskim Bemowie](docs/assets/weather-pl.jpeg)](docs/assets/weather-pl.jpeg)

Na telefonie tę zakładkę znajdziesz pod nazwą **Pogoda**. Sprawdź pogodę i jakość powietrza według modeli Open-Meteo dla Warszawy-Bemowa. W **Historii** wybierz parametr i okres. W sekcji **Słońce i Księżyc** zmień datę, aby sprawdzić zachód słońca, zmierzch i złotą godzinę. Przycisk **Teraz** przywraca bieżącą datę.

## Smart TV

[![Pobieranie w tle i dzienne zapytania TMDB](docs/assets/smart-tv-pl.jpeg)](docs/assets/smart-tv-pl.jpeg)

1. Otwórz `/smart-life?tab=smart-tv` i w **Ustawieniach** zapisz swoje platformy dostępne w Polsce. Opcjonalnie zaimportuj CSV z IMDb lub [Filmweb2Letterboxd](https://github.com/JSerwatka/Filmweb2Letterboxd).
2. Przejrzyj **Dla Ciebie** i **Nowości**. Zapisz tytuł w sekcji **Moja lista** lub wyszukaj go w **Katalogu**. Pierwsza strona pokazuje do 18 tytułów. Licznik bazy obejmuje też pozycje spoza aktualnej oferty.
3. Oznacz tytuł jako obejrzany, aby wykluczyć go z nowych propozycji. Opcjonalna ocena 1–10 aktualizuje rekomendacje lokalnie. Na preferencje aktorskie wpływają tylko ocenione przez Ciebie role. Oceny zmienisz lub usuniesz w **Historii**.
4. **Oglądaj na TV** może otworzyć aplikację streamingową. Przejście do karty filmu wymaga zgodnego linku i pilota. W Titan OS może być konieczne wyszukanie tytułu w aplikacji.

W **Katalogu** i **Ustawieniach** możesz wstrzymać pobieranie po bieżącej stronie i wznowić je nawet po restarcie. Porównaj nowe tytuły, zapytania i błędy z 7 lub 30 dni. Odczyty z pamięci podręcznej nie zwiększają licznika zapytań.

## Uruchomienie

Z katalogu głównego Venoma zainstaluj moduł w środowisku backendu.

```bash
git clone https://github.com/mpieniak01/venom-module-smart-life.git modules/venom-module-smart-life
.venv/bin/python -m pip install -e ./modules/venom-module-smart-life
```


1. Do `API_OPTIONAL_MODULES` dopisz `manifest:/pełna/ścieżka/do/venom/modules/venom-module-smart-life/module.json`, podstawiając właściwą ścieżkę. W profilu frontendu ustaw `NEXT_PUBLIC_FEATURE_SMART_HOME=true`.
2. Zapisz token Home Assistanta w `~/.config/venom/smart-home.token` z uprawnieniami `600`. Wskaż urządzenia w `~/.config/venom/smart-home.json`. Zobacz [przykłady konfiguracji](docs/PL/CONFIGURATION.md#włączenie-modułu).
3. Dla aktywności ustaw `VENOM_SMART_HOME_ACTIVITY_ENABLED=1` w backendzie. Dla Smart TV wpisz [API Read Access Token z TMDB](https://www.themoviedb.org/settings/api) jako wartość `TMDB_READ_TOKEN` w lokalnym pliku `.env.dev` backendu bez prefiksu Bearer. Nie umieszczaj kluczy w publicznych zmiennych frontendu.
4. Uruchom Venoma ponownie i otwórz `/smart-life`. Jeśli brakuje stanów urządzeń, sprawdź połączenie z Home Assistantem i uprawnienia tokenu, a następnie kliknij **Odśwież**.

Dane o dostępności pochodzą z [JustWatch przez TMDB](https://developer.themoviedb.org/reference/movie-watch-providers).

This product uses the TMDB API but is not endorsed or certified by TMDB.
