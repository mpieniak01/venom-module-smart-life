# Smart Life — konfiguracja i obsługa

[English](../../README.md) · [Przegląd po polsku](../../README_PL.md)

Moduł udostępnia panel `/smart-life` oraz widok **Pilot** w Czacie 2.0 pod adresem `/chat2/pilot`. Bieżące stany pobiera przez lokalne API Home Assistanta pod adresem `http://127.0.0.1:8123`.

## Codzienna obsługa

Home Assistant udostępnia integracje urządzeń, zdarzenia i historię. W lokalnej instalacji Ubuntu-Venom działa w osobnym środowisku Pythona. Z włączonym Smart Life backend Venoma uruchamia Home Assistanta razem ze sobą i zatrzymuje uruchomiony przez siebie proces przy zamknięciu. Historia zbiera się w czasie działania Home Assistanta. Jeżeli backend zastanie działające API Home Assistanta, korzysta z istniejącej instancji.

Instalacje używające kontenera nadal mogą uruchamiać istniejący kontener `home-assistant` przez Docker. Tryb natywny wybiera wpis `native_home_assistant` w konfiguracji Smart Life.

| Komunikat w Smart Home | Co sprawdzić |
| --- | --- |
| **Home Assistant · online** | Venom odczytał listę wybranych encji. Status konkretnego urządzenia znajdziesz na jego karcie. |
| **Home Assistant nie odpowiada** | W trybie natywnym zajrzyj do `home-assistant-launch.log` w katalogu danych. W trybie kontenerowym sprawdź stan kontenera `home-assistant`. Panel Home Assistanta jest pod adresem [127.0.0.1:8123](http://127.0.0.1:8123/). |
| **Home Assistant odrzucił token Venoma** | Sprawdź token dostępu Home Assistanta zapisany po stronie backendu. |
| **Home Assistant odpowiada błędem** | Otwórz jego panel i sprawdź stan integracji Xiaomi Home. |
| **Panel nie może odczytać danych z Venoma** | Sprawdź lokalny backend Venoma. |

Panel odświeża stany po zdarzeniach Home Assistanta przekazywanych przez backend. Po utracie strumienia przechodzi na odczyt przez REST co 10 sekund, gdy karta jest widoczna. Przy utracie połączenia ukrywa poprzednie stany i blokuje sterowanie urządzeniami do udanego odczytu. Przycisk **Odśwież** pozwala sprawdzić połączenie od razu.

## Sekcje panelu

**Smart Home** grupuje urządzenia, historię domu, sceny i automatyzacje. **Aktywność użytkownika**
pokazuje zapisy z telefonu i importów. **Warunki zewnętrzne** (na telefonie
**Pogoda**) pokazują bieżące i zapisane dane dla Warszawy-Bemowa. **Smart TV** łączy katalog, rekomendacje i oceny. Stary adres
`/smart-home` prowadzi do Smart Life. Integracje używają klucza `smart_home`
i prefiksu API `/api/v1/smart-home`.

## Urządzenia i historia

W Pilocie przy szerokości widoku do 800 px dotknięcie karty zmienia zasilanie obsługiwanego urządzenia. Zielone podświetlenie oznacza, że urządzenie jest włączone. Lewa strzałka rozwija opcje jednej karty naraz, jeśli są dostępne, a prawa otwiera szczegóły. W desktopowym Pilocie zasilaniem steruje osobny przełącznik. Na szerokim ekranie dostępne opcje są od razu widoczne na karcie. Samodzielny panel Smart Life korzysta z osobnych przełączników przy każdej szerokości.

Poziome przeciągnięcie od dowolnego miejsca na suwaku zmienia obecną wartość o wielkość ruchu. Pionowy gest nad suwakiem przewija listę.

- **Urządzenia** pokazują stan i szczegóły dostępne w Home Assistancie. Na włączonym świetle ustaw jasność, wybierz próbkę RGB albo zmień temperaturę barwową. Panel reaguje od razu. W trakcie wysyłania polecenia można dalej regulować światło. Po odpowiedzi panel wysyła najnowszą oczekującą wartość. Jasność używa skali Home Assistanta od 1 do 255 i pokazuje 100% po odczycie 255. Dla grupy z `brightness_members` panel pokazuje odczyty poszczególnych żarówek.
- Na karcie **Oczyszczacz powietrza** można zmienić tryb oraz odczytać PM2.5, procent życia filtra, czas użycia i pozostałe dni. Lista trybów zależy od urządzenia. Po włączeniu oczyszczacza w trybie **Ręczny** można ustawić poziom 0–14, jeśli integracja udostępnia tę funkcję. Odczyt obrotów wentylatora (RPM) pokazuje bieżącą prędkość. Wartość 0% to odczyt czujnika.
- Karta **Monitoring** pozwala sterować właściwością `on` w usłudze Xiaomi Camera Control. Obecna integracja Home Assistanta udostępnia ustawienia kamery bez źródła obrazu. Gniazdko oczyszczacza obsługuje włączanie i wyłączanie. Odkurzacz pokazuje akcje dostępne dla bieżącego stanu, m.in. rozpoczęcie lub wznowienie sprzątania, pauzę, stop i powrót do bazy.
- **Odkurzacz → szczegóły** (kliknij nazwę Xiaomi Robot Vacuum H40). Dla standardowego identyfikatora Xiaomi Home `vacuum.xiaomi_<region>_<numer>_ov51gl` panel pokazuje aktywną mapę, nazwy pokoi, liczbę kopii i dostępność odnośników do planu oraz trasy. Odnośnik nie potwierdza pobrania pliku. Lista pokojów jest widoczna po dopasowaniu `map_uid` do numeru obiektu aktywnej mapy. Przy uciętym JSON lub braku czujnika pojawi się „Brak danych”. Panel korzysta z pięciu lokalnych odczytów HA w istniejącym odświeżaniu szczegółów. Zamknięcie okna kończy odczyty. Sam odczyt metadanych nie wymaga logowania do Xiaomi w Venomie. [Mapa interaktywna](#mapa-h40) wymaga osobnej sesji Xiaomi Home.
- W desktopowym Pilocie i w samodzielnym Smart Life okno szczegółów otwiera kliknięcie nazwy. Okno pokazuje odczyty i czas ostatniej zmiany stanu. Z tego okna można przejść do historii wybranego urządzenia.
- W zakładce **Historia** wybierz urządzenie i zakres **24 godziny** lub **7 dni**. Dla oczyszczacza lista obejmuje stan, tryb i zapisane pomiary. Karta wykresu pokazuje trend PM2.5. Dla świateł karta aktywności przedstawia zapisane włączenia i wyłączenia, z przerwami w okresach bez odczytu. Wykres pojawia się, gdy w zakresie jest co najmniej jeden zapis stanu włączenia lub wyłączenia. Dostępność zapisów zależy od konfiguracji i retencji historii Home Assistanta. Monitoring pokazuje zdarzenia ruchu i głośnego dźwięku, H40 odczyty akumulatora, a gniazdko moc, licznik i dostępne dobowe zużycie energii.

## Obraz z kamery

Smart Life może przechwycić pojedynczą klatkę z C500 Pro przez [adapter bezpośredni](../../tools/c500-snapshot/README.md). Home Assistant dostarcza zdarzenia, w tym wykrycie osoby w strefie, a Smart Life przechowuje ostatnią klatkę i wynik w pamięci. Przechwytywanie wymaga FFmpeg w środowisku backendu. Analiza korzysta z lokalnego Ollama na `127.0.0.1:11434` i modelu `gemma4:e4b`. Model można pobrać poleceniem `ollama pull gemma4:e4b`.

### Podgląd, ruch i nagrywanie C500 Pro

Rozwiń kartę **Monitoring**, aby zobaczyć bieżący obraz z kamery i sterować strzałkami. Kliknięcie obrazu otwiera większy podgląd w szczegółach, gdzie dostępne są również strzałki i wynik ostatniej analizy. Venom współdzieli sesję między widzami i zamyka ją po zamknięciu ostatniego podglądu. Analiza Gemmą nadal uruchamia się po wykryciu osoby w strefie.

W szczegółach strzałki obok zoomu obracają kamerę i zmieniają jej nachylenie. Do strzałek i podglądu ustaw `"live_view": true` w `camera_analysis` i zbuduj aktualny adapter C500 Pro. Suwak 1×–6× powiększa obraz w panelu.

W szczegółach **Monitoringu** możesz wybrać zapisaną pozycję obiektywu, ustawić tryb patrolu i włączyć patrol lub automatyczne śledzenie człowieka. Obiekt `camera_control` dodaj do wpisu kamery obok `camera_analysis`, używając identyfikatorów encji z integracji Xiaomi Home. Encje `Fav Area` i `Active Fav Area` udostępniają nazwy i indeksy pozycji zapisanych w Xiaomi Home.

```json
{
  "camera_control": {
    "presets": "text.monitoring_fav_area",
    "active_preset": "number.monitoring_active_fav_area",
    "patrol": "switch.monitoring_cruise",
    "patrol_mode": "select.monitoring_cruise_mode",
    "human_tracking": "switch.monitoring_human_tracking",
    "recording_mode": "select.monitoring_recording_mode"
  }
}
```

Opcjonalne pole `recording_mode` wskazuje encję `Recording Mode` z integracji Xiaomi Home. Umożliwia wybór zapisu ciągłego, zapisu po wykryciu ruchu lub wyłączenie zapisu. Zanotowany tryb dotyczy zapisu samej kamery i korzysta z nośnika obsługiwanego przez kamerę.

## Decyzja architektoniczna

Home Assistant pozostaje centralą urządzeń, a Venom jest panelem codziennego sterowania. Zakończyliśmy projekt Google Home Bridge, gdy oficjalna integracja Xiaomi Home w Home Assistancie pozwoliła potwierdzić sterowanie fizyczną Lampką z Venoma.

## Natywny Home Assistant w Ubuntu-Venom

Do wspólnego startu i bezpiecznego zapisu historii przy zamknięciu użyj wersji Venoma zawierającej [poprawkę zamykania backendu](https://github.com/mpieniak01/Venom/pull/654). Home Assistant 2026.12.0 wymaga Pythona 3.14.2 lub nowszego.

```bash
runtime="$HOME/.local/share/venom/home-assistant"
install -d -m 700 "$runtime" "$runtime/config"
python3.14 -m venv "$runtime/venv"
"$runtime/venv/bin/python" -m pip install 'homeassistant==2026.12.0'
```

Pole `native_home_assistant` w lokalnym pliku `~/.config/venom/smart-home.json` wskazuje plik wykonywalny Home Assistanta i jego katalog danych. Obie ścieżki są bezwzględne. W Ubuntu-Venom używamy osobnego środowiska `~/.local/share/venom/home-assistant/venv` i katalogu danych `~/.local/share/venom/home-assistant/config`.

```json
{
  "native_home_assistant": {
    "executable": "/home/ubuntu/.local/share/venom/home-assistant/venv/bin/hass",
    "config_dir": "/home/ubuntu/.local/share/venom/home-assistant/config"
  }
}
```

Dodaj ten wpis obok istniejącego pola `devices`. W `configuration.yaml` Home Assistanta ustaw `http.server_host` na `127.0.0.1` i pozostaw port 8123. Przy przenoszeniu instalacji zatrzymaj poprzednią instancję przed ostatnią kopią katalogu danych. Katalog zawiera bazę historii oraz dane logowania w ukrytym podkatalogu `.storage`. Po skopiowaniu konfiguracji z kontenera sprawdź pole `storage_path` wpisu `xiaomi_home` w pliku `.storage/core.config_entries`. Jeżeli wskazuje stary katalog `/config/.storage/xiaomi_home`, zmień je na bezwzględną ścieżkę do skopiowanego katalogu `.storage/xiaomi_home` przed uruchomieniem Home Assistanta. Aktualizację wersji Home Assistant Core obsługujemy we własnym środowisku Pythona.

## Włączenie modułu

- Sklonuj to repozytorium jako `modules/venom-module-smart-life` w katalogu Venoma. Z katalogu głównego Venoma zainstaluj pakiet w środowisku backendu:

  ```bash
  .venv/bin/python -m pip install -e ./modules/venom-module-smart-life
  ```

- Dopisz do listy `API_OPTIONAL_MODULES` wpis `manifest:/ścieżka/do/venom/modules/venom-module-smart-life/module.json`. Jeśli aktualizujesz Google Home Bridge, usuń z listy jego wpis i zastąp go wpisem Smart Life.
- Ustaw `NEXT_PUBLIC_FEATURE_SMART_HOME=true` w profilu frontendu Venoma. Po zapisaniu ustawień uruchom ponownie Venoma przez jego standardowy launcher.
- W pliku `~/.config/venom/smart-home.token` zapisz token Home Assistanta dostępny tylko dla użytkownika backendu. Ustaw uprawnienia `600`.
- W pliku `~/.config/venom/smart-home.json` zapisz wybrane encje.

```json
{
  "devices": [
    {"entity_id": "light.lampka", "name": "Lampka", "power_control": true},
    {"entity_id": "vacuum.odkurzacz", "name": "Odkurzacz"}
  ]
}
```

`power_control` pozwala włączać i wyłączać skonfigurowane encje `light` i `switch`. Dla odkurzacza dodaj `vacuum_control: true` do wpisu w `devices`, aby udostępnić jego akcje. Po poleceniu moduł odczytuje stan z Home Assistanta i pokazuje, czy został potwierdzony. Aby udostępnić sterowanie kamerą, dodaj encję `switch` wystawioną przez integrację Xiaomi z `device_type: "camera"` i `power_control: true`.

W czacie i głosie Venoma Full polecenia „włącz lampkę”, „zgaś lampkę” oraz pytanie „czy lampka świeci?” używają nazwy z panelu. Możesz też wpisać `/dom wlacz lampke` lub `/dom stan Lampka`. Polskie znaki są opcjonalne we wpisywanym poleceniu. Dodatkowe nazwy urządzenia można wpisać w `conversation_aliases`, np. `["światło na biurku"]`. Wystarczy jedna pisownia aliasu. Polecenia sterujące wymagają dostępu operatora i obsługi zasilania przez urządzenie.

`/dom urządzenia` wyświetla nazwy z panelu. `/dom możliwości Żyrandol` podaje ustawienia zgłoszone przez urządzenie, a `/dom stan Oczyszczacz – kuchnia` pokazuje jego stan, bieżący tryb i dostępne pomiary.

| Obszar | Przykładowe polecenia |
| --- | --- |
| Światła i Ambilight | „Ustaw jasność lampki na 40%”, „ustaw kolor Żyrandol na niebieski”, „ustaw temperaturę barwową Lampka na 3000 K”, „ustaw efekt Ambilight na video_standard” |
| Odkurzacz | „Uruchom odkurzacz”, „wstrzymaj odkurzacz”, „zatrzymaj odkurzacz”, „odeślij odkurzacz do bazy”, „ustaw tryb odkurzacza na mopowanie” |
| Oczyszczacz | „Ustaw tryb Oczyszczacz – kuchnia na automatyczny”, `/dom odczyty Oczyszczacz – kuchnia` |
| Telewizor | „Pogłośnij telewizor”, „wycisz telewizor”, „uruchom aplikację Netflix na Philips TV”, „odtwórz muzykę na telewizorze”, `/dom pilot Philips TV góra` |
| Sceny | `/dom sceny`, „włącz scenę Wieczór” |
| Aktywność | `/dom zegarek`, `/dom zegarek 7 dni`, `/dom zegarek 30 dni` |

Podsumowanie zegarka obejmuje dostępne dane o ruchu, śnie, pomiarach i treningach. Domyślnie pokazuje bieżącą dobę w strefie ustawionej dla aktywności. Dla każdej metryki wybiera po jednej wartości na dzień, z pierwszeństwem Health Connect. Dłuższy zakres pokazuje sumy lub średnie wraz z liczbą dni z danymi. Blok zawiera czas ostatniej synchronizacji, jeżeli jest zapisany.

Dla oczyszczacza można dodać obiekt `purifier` do urządzenia w `devices`. `mode` wskazuje encję `select`, a `sensors` przypisuje encje `sensor` do pomiarów.

```json
{
  "entity_id": "switch.oczyszczacz",
  "name": "Oczyszczacz powietrza",
  "power_control": true,
  "purifier": {
    "mode": "select.tryb_oczyszczacza",
    "sensors": {
      "pm25": "sensor.oczyszczacz_pm25",
      "filter_life": "sensor.oczyszczacz_filtr_procent",
      "filter_used": "sensor.oczyszczacz_filtr_godziny",
      "filter_left": "sensor.oczyszczacz_filtr_dni"
    }
  }
}
```

Dodatkowe odczyty do okna urządzenia można dopisać do `details` we wpisie w `devices`. Każdy odczyt ma `entity_id`, `name` i opcjonalnie `unit`, jeśli Home Assistant nie zgłasza jednostki. `details` udostępnia odczyt wymienionych encji w oknie urządzenia.

Włącz historię odczytu przez `history: true` w `details`. Dla wykresu odczytu dodaj `chart: true` i jednostkę `unit`. Pole `energy_sensor` wskazuje czujnik zużycia energii obsługiwany przez statystyki Home Assistanta. Pole `vacuum_mode` wskazuje encję `select` odpowiadającą za tryb sprzątania H40. Opcje efektu światła pochodzą z `effect_list` w Home Assistancie.

W zakładce **Sceny** kliknij kafelek, aby uruchomić scenę. Osobna strzałka obok kafelka rozwija podgląd. Dla wpisów `lights` podgląd pokazuje skonfigurowany stan, jasność i temperaturę barwową urządzeń z `devices`.

Sceny edytujesz w Smart Life lub Pilocie. Oba widoki oraz czat korzystają z jednej
biblioteki w pliku `home.sqlite3` w katalogu danych modułu. Przy pierwszym odczycie
Venom importuje wpisy `scenes` z konfiguracji JSON i zachowuje ich kolejność.
Kolejna edycja odbywa się w panelu. Jeśli światło ma mieć stały `device_id`,
ustaw go w inwentarzu przed pierwszym importem scen. Przy zmianie encji HA
pozostaw ten identyfikator. Jeśli dodasz go do światła używanego już przez
zapisaną scenę, otwórz scenę w edytorze, usuń stary cel, dodaj światło pod nowym
identyfikatorem, odtwórz jego ustawienia i zapisz scenę. Restart zachowuje
dotychczasowe klucze. Zapis korzysta z rewizji, więc równoległa edycja starszej
wersji zgłasza konflikt.

Każdy wpis w `scenes` przed migracją ma nazwę i wskazuje albo `entity_id` istniejącej sceny Home Assistanta, albo `lights`. Opcjonalne pole `description` opisuje działanie sceny, także gdy ustawienia istniejącej sceny są dostępne wyłącznie w Home Assistancie.

```json
{
  "scenes": {
    "dobranoc": {
      "name": "Dobranoc",
      "entity_id": "scene.dobranoc",
      "description": "Ustawienia oświetlenia na noc."
    },
    "wieczor": {
      "name": "Wieczór",
      "lights": {"light.lampka": {"state": "on", "brightness": 64, "color_temp_kelvin": 2700}}
    }
  }
}
```

### Przykładowe sceny oświetlenia na cały dzień

Opcjonalne szablony (nie są automatycznie ładowane):

- [Sceny Venoma](../../examples/daily-lighting.venom.example.json) — ustawienia świateł, pełny podgląd w Smart Life i Pilocie.
- [Sceny Home Assistanta](../../examples/daily-lighting.ha.example.json) — odwołania do istniejących scen HA, z opisem informacyjnym zamiast szczegółowego podglądu.

| Scena | Lampka | Żyrandol | Temperatura |
| --- | ---: | ---: | ---: |
| Poranek | 65% | 80% | 4000 K |
| Praca przy PC | 85% | 45% | 4500 K |
| Odpoczynek | 35% | 25% | 3000 K |
| Kino | 10% | wył. | 2700 K |
| Wieczór | 20% | 10% | 2700 K |
| Dobranoc | wył. | wył. | — |

Wybierz jeden wariant. Przed użyciem zastąp wszystkie znaczniki identyfikatorami
z własnej instalacji. W wariancie Venoma światła muszą znajdować się w `devices`
i mieć włączone sterowanie; sprawdź obsługiwany zakres jasności i temperatury
każdego urządzenia. W wariancie HA najpierw skonfiguruj odpowiednie sceny w HA;
opisy nie ustawiają parametrów i trzeba je aktualizować po zmianach w HA.

Przed pierwszym uruchomieniem biblioteki możesz scalić wybrane wpisy z obiektem
`scenes` w `smart-home.json`. W istniejącej bibliotece dodaj sceny w panelu.
Starsze odwołania do scen HA pozostają dostępne do uruchomienia. Nie kopiuj szablonu ze znacznikami bez zmian.
Jasność w JSON ma skalę 1–255; przy wyłączeniu pomijamy jasność i temperaturę.
Wariant Venoma steruje wyłącznie światłami wymienionymi w `lights`. W wariancie
HA aktywacja obejmuje wszystkie urządzenia zapisane w scenie, w tym TV lub
Ambilight, jeśli zostały do niej dodane. Przed aktywacją sprawdź skład sceny w HA.
Szablony nie zawierają harmonogramu.

Przed aktualizacją zachowaj lokalny plik konfiguracji. Przed wycofaniem aktualizacji
pobierz aktualne definicje przez `GET /api/v1/smart-home/scenes/export` jako operator,
zachowaj kopię bazy i uzupełnij pole `scenes` w pliku poprzedniej wersji. Ta wersja
obsługuje maksymalnie 20 wpisów w JSON.

Najpierw otwórz zakładkę Sceny i użyj wyłącznie osobnej strzałki podglądu
([PR #15](https://github.com/mpieniak01/venom-module-smart-life/pull/15)).
Kliknięcie kafelka aktywuje scenę — nie jest podglądem.

### Sterowanie telewizorem

Otwórz **Smart Home → Philips TV** na komputerze lub telefonie w zaufanej sieci Wi-Fi.
Wybierz ikonę **Netflix** albo **YouTube**, a potem nawiguj po ekranie telewizora
strzałkami i środkowym **OK**. Dostępne są też **Wstecz** i **Home**. Gdy fokus jest na
krzyżaku pilota, działa klawiatura. **Enter** odpowiada **OK**, a **Esc** odpowiada **Wstecz**.

- **Włącz muzykę z YouTube** odtwarza materiał ustawiony w skrypcie Home Assistant.
  Po starcie można zmienić materiał w samej aplikacji YouTube.
- **Odtwórz link YouTube** rozwija pole na jednorazowy link do filmu lub transmisji.
  Wklej link i wybierz **Odtwórz**. Skrót muzyki zachowuje swój zapisany materiał.
  Link do całej playlisty nie jest obsługiwany. Link zawierający identyfikator filmu
  otwiera wskazany film.
- **Philips TV – Ambilight** jest osobną kartą światła. Pokazuje jasność, kolor i efekty
  udostępniane przez Home Assistant. Głośność krokowa i wyciszenie są na karcie TV,
  gdy telewizor zgłasza ich obsługę.

W instalacji z Philipsem 55PML9019/12 uruchamianie Netflixa i YouTube potwierdzono przez
DIAL. Pozostałe aplikacje można otworzyć na ekranie telewizora za pomocą pilota Venoma.
Wake-on-LAN nie wybudził tego egzemplarza podczas próby. Panel potwierdza przyjęcie
polecenia przez Home Assistant. Bezpośrednie potwierdzenie stanu pokazuje tam, gdzie
Home Assistant udostępnia odpowiedni odczyt.

#### Konfiguracja telewizora

Sparuj urządzenie w Home Assistant przy użyciu [Philips Titan OS TV](https://github.com/ksooo/ha-philips-titanos#setup)
i dodaj odtwarzacz [YouTube on TV](https://github.com/jorgediez/ha-youtube-on-tv#setup).
Parowanie, skrypt muzyki i selektor aplikacji działają w Home Assistant. Konfiguracja
Venoma wskazuje ich encje. Selektor aplikacji jest opcjonalny. W bieżącej instalacji
udostępnia go lokalny komponent Titan OS, który dla Netflixa i YouTube używa DIAL.

Dodaj poniższe obiekty do tablicy `devices` w pliku `smart-home.json`. Dopasuj nazwy
encji do własnego rejestru Home Assistant. `app_allowlist` ogranicza wystawione aplikacje
do podanych nazw i kolejności. Jedna lub dwie dostępne aplikacje pojawiają się jako kafelki.
Pole `ambilight` w sekcji `television` grupuje wskazane światło w karcie telewizora.
Encję światła nadal dodaj do `devices`, aby zachować sterowanie i historię.
Przełącznik zasilania telewizora wymaga `power_control: true` i obsługi danej akcji przez encję w Home Assistancie.

```json
[
  {
    "entity_id": "media_player.55pml9019_12",
    "name": "Philips TV",
    "power_control": true,
    "television": {
      "remote": "remote.55pml9019_12",
      "ambilight": "light.55pml9019_12_ambilight",
      "apps": "select.philips_titan_os_aplikacje_aplikacja",
      "app_allowlist": ["Netflix", "YouTube"],
      "music_script": "script.philips_titan_youtube_music",
      "youtube_player": "media_player.youtube_on_55pml9019_12"
    }
  },
  {
    "entity_id": "light.55pml9019_12_ambilight",
    "name": "Philips TV – Ambilight",
    "power_control": true
  }
]
```

Dla skrótu muzyki dodaj w Home Assistant skrypt, który wywołuje `media_player.play_media`.
Podstaw własną encję YouTube i wybrany publiczny lub prywatny materiał dostępny dla TV.

```yaml
philips_titan_youtube_music:
  alias: Philips TV – muzyka z YouTube
  mode: single
  sequence:
    - action: media_player.play_media
      target:
        entity_id: media_player.youtube_on_55pml9019_12
      data:
        media_content_type: video
        media_content_id: "WKLEJ_LINK_DO_FILMU_LUB_TRANSMISJI"
```

API Venoma używa prefiksu `/api/v1/smart-home`. Smart Home działa z komputera w profilu `secure` oraz dla operatorów na skonfigurowanym wejściu `trusted_lan`. Na telefonie podłączonym do tej samej zaufanej sieci Wi-Fi otwórz adres LAN panelu z końcówką `/smart-life`. Token Home Assistanta pozostaje w backendzie, a polecenia z LAN muszą pochodzić z tego samego originu, z którego otwarto panel.

Instrukcję konfiguracji portu, dozwolonych adresów i zapory znajdziesz w [przewodniku LAN Venoma](https://github.com/mpieniak01/Venom/blob/main/docs/PL/HTTP_LAN_ACCESS.md).


## Aktywność użytkownika

Zakładka pokazuje kroki, dystans, sen, tętno, SpO₂ i kalorie aktywne. Ukończone
treningi mają osobną listę. Kalorie całkowite, stres i tętno spoczynkowe
pojawiają się w tej samej siatce kart, gdy źródło je udostępnia. Archiwum Mi
Fitness, lokalne próbki i bieżąca synchronizacja mają osobne serie. Dzień z
końca eksportu albo z bieżącej próbki może obejmować tylko część doby.

Aby włączyć zakładkę, ustaw `VENOM_SMART_HOME_ACTIVITY_ENABLED=1` w środowisku
backendu. Dostęp do aktywności podlega tej samej polityce operatora Venoma
co urządzenia Smart Home. Profil `secure` udostępnia ją przez wejście lokalne,
a profil `trusted_lan` przez skonfigurowane adresy panelu w zaufanej sieci.

Otwórz **Smart Life → Aktywność użytkownika** w tym samym panelu co urządzenia.
W instalacji dev na porcie `3300` użyj na PC
`http://127.0.0.1:3300/smart-life`, a na telefonie tego samego portu i ścieżki
pod adresem LAN komputera. Oba adresy korzystają z tej samej instancji Venoma,
tego samego API i tej samej bazy. Dostęp wynika z profilu Venoma.

Filtr **Bieżące / Wszystkie / Archiwum** obejmuje karty, wykresy, tabele,
sesje snu i treningi. **Bieżące** pokazuje dostawy Life Dashboard z Health
Connect, a **Archiwum** dane z archiwum Mi Fitness. Domyślne **Wszystkie**
obejmuje także wcześniejsze importy jako osobne serie na wykresie.

W zakresie **7, 30 i 90 dni** karta pokazuje **sumę / średnią dzienną**,
zaokrąglone do pełnych jednostek, oraz liczbę dni z danymi. Podsumowanie
dystansu używa pełnych metrów. Gdy dostępne są
archiwum i Health Connect, podsumowanie **Wszystkie** wybiera po jednej
wartości na dzień i używa Health Connect tam, gdzie źródła się pokrywają.
Brakujące dni nie wchodzą do średniej. Bieżące wartości z niepełnej doby
są oznaczone. W **24 h** kafle kroków, dystansu i kalorii pokazują sumę od
północy z Health Connect, z etykietą **Dzisiaj**. Wykres nadal obejmuje
próbki z ostatnich 24 godzin i osobno pokazuje źródła. Gdy Health Connect
nie dostarczył sumy za bieżący dzień, kafel oznacza odczyt z ostatniej
godziny z danymi. Tętno, SpO₂ i inne pomiary nadal pokazują ostatni odczyt.

Widoczna zakładka odświeża się co 30 sekund i po powrocie do panelu. Nagłówek
pokazuje osobno ostatni pomiar w bazie, ostatnią dostawę z telefonu i ostatni
udany odczyt panelu. Po błędzie odświeżenia panel oznacza dane z ostatniego
udanego odczytu. Nowe pomiary pojawiają się po synchronizacji telefonu.
Strefę osi czasowej można ustawić przez `VENOM_SMART_HOME_ACTIVITY_TIMEZONE`,
domyślnie `Europe/Warsaw`. Podczas oglądania Aktywności panel wstrzymuje
odczyty urządzeń i wznawia je po powrocie do Smart Home.

Z katalogu głównego Venoma uruchom najpierw podgląd importu.

```bash
PYTHONPATH=modules/venom-module-smart-life .venv/bin/python -m venom_module_smart_home.activity_import archive /ścieżka/do/MiFitness --dry-run
PYTHONPATH=modules/venom-module-smart-life .venv/bin/python -m venom_module_smart_home.activity_import health-connect /ścieżka/do/próbki.json --dry-run
```

Po sprawdzeniu liczby poprawnych wierszy powtórz wybrane polecenie bez
`--dry-run`. Użyj tego samego profilu i przestrzeni `STORAGE_PREFIX` co backend.
Moduł zapisuje dane w `data/modules/<scope>/smart_home/activity.sqlite3`.
Ponowny import tego samego wejścia zachowuje liczbę rekordów. Źródłowe pliki
można trzymać poza katalogiem repozytorium.

Import pliku Health Connect obsługuje kroki, sen, tętno i SpO₂. Moduł pobiera
wykresy po wejściu w zakładkę i korzysta z osobnej bazy, więc historia aktywności
działa również podczas przerwy w Home Assistant.

### Skąd pochodzą dane aktywności

| Skąd | Co płynie do Venoma |
| --- | --- |
| Zegarek Xiaomi przez Mi Fitness | Mi Fitness odbiera pomiary zegarka i zapisuje wybrane dane w Health Connect. W próbie potwierdziliśmy sen z fazami, tętno i SpO₂ od Mi Fitness. |
| Telefon z Androidem | Telefon dokłada własne wpisy aktywności. Na Xiaomi 14T zarówno telefon, jak i Mi Fitness zapisywały kroki i kalorie aktywne. Sprawdzony dystans pochodził z telefonu. |
| Health Connect przez Life Dashboard | Health Connect wylicza sumy dobowe według priorytetów źródeł. Life Dashboard przekazuje je do Venoma razem z wybranymi pomiarami i sesjami. Venom pokazuje nazwę Mi Fitness przy pomiarach, których źródło potwierdzają metadane. |
| Archiwum Mi Fitness i import próbki | Pliki zachowują dane dostępne w momencie eksportu. Venom pokazuje je obok bieżącej synchronizacji, również gdy serie obejmują ten sam dzień. |

Venom pokazuje sumę dobową z Health Connect jako osobną serię. Gdy telefon i
zegarek zapiszą kroki w tym samym czasie, Health Connect stosuje priorytet
źródeł. Odczyty zapisane w różnych przedziałach mogą wejść do tej samej sumy.
Panel pokazuje historię z importów obok niej, bez dodawania wartości z kilku
serii. [Zasady sumowania w Health Connect](https://github.com/owen282000/life-dashboard-companion-app/blob/1.36.0/docs/webhook.md#daily-totals)

### Automatyczna synchronizacja z telefonu

Life Dashboard Companion czyta dane z Android Health Connect i wysyła je
bezpośrednio przez HTTPS. Venom zapisuje sumy dobowe kroków, dystansu, kalorii
aktywnych i kalorii całkowitych. Odbiera też pojedyncze pomiary tętna i SpO₂,
sesje i fazy snu oraz ukończone treningi. Jeśli źródło raportuje dystans lub
kalorie dla konkretnego treningu, Venom pokazuje je przy sesji. Surowe
przedziały kroków, dystansu i kalorii są zapisywane osobno do analizy.
Odbiornik zachowuje przedział, który jeszcze trwa, z oznaczeniem niepełności.

Odbiornik przetwarza korekty sum dobowych, pomiarów i usunięć według
licznika wysyłek w obrębie jednej instalacji aplikacji. Opóźniona dostawa
może uzupełnić brakujące pomiary i dni. Wykresy dobowe pokazują bieżący dzień jako niepełny i podają
czas ostatniej synchronizacji. Dostępność pomiarów zależy od danych
zapisanych w Health Connect przez aplikacje na telefonie.
[Format i zasady wysyłki Life Dashboard](https://github.com/owen282000/life-dashboard-companion-app/blob/1.36.0/docs/webhook.md)

Odbiornik działa jako osobny proces z jednym adresem do zapisu. Użyj tego samego
katalogu roboczego i profilu przechowywania co backend Venoma. Polecenie
poniżej uruchamia nasłuch na loopback. Wygeneruj sekret tylko przy pierwszej
konfiguracji lub świadomej wymianie klucza. Przy przenoszeniu odbiornika
możesz zachować dotychczasowy plik sekretu.

```bash
mkdir -p ~/.config/venom
(umask 077; set -o noclobber; openssl rand -hex 32 > ~/.config/venom/activity-sync.secret)
export VENOM_SMART_HOME_ACTIVITY_SYNC_SECRET_FILE="$HOME/.config/venom/activity-sync.secret"
PYTHONPATH=modules/venom-module-smart-life .venv/bin/python -m uvicorn \
  venom_module_smart_home.api.activity_sync:create_app --factory \
  --host 127.0.0.1 --port 8899 --no-proxy-headers \
  --ssl-certfile /ścieżka/do/cert.pem --ssl-keyfile /ścieżka/do/key.pem
```

Wybierz sposób udostępnienia portu TCP 8899 w prywatnej sieci.

- Przy bezpośrednim dostępie ustaw w `--host` adres IP prywatnego interfejsu
  komputera z odbiornikiem. Zezwól w zaporze na połączenia do tego portu
  z podsieci telefonu.
- Przy przekierowaniu Windows–WSL zostaw w Uvicornie `--host 127.0.0.1`.
  Jeśli odbiornik WSL jest osiągalny z Windows pod `127.0.0.1:8899`, ustaw
  przekierowanie TCP (`portproxy`) z prywatnego adresu Windows na ten
  adres loopback i port. Ogranicz regułę zapory do profilu prywatnego i
  podsieci telefonu. TLS kończy się w odbiorniku WSL.

W **Health** ustaw pełny adres webhooka, np.
`https://venom-host:8899/api/v1/smart-home/activity/sync`. Nazwa lub IP używane
przez telefon muszą należeć do SAN certyfikatu odbiornika. Do prób po loopback
użyj certyfikatu zawierającego również tę nazwę lub adres. Czat, Pilot i
odczyt aktywności korzystają z portu panelu.

1. Przy zmianie samego URL zapisz nowy adres i pozostaw **Signing secret**,
   jeśli odbiornik nadal używa tego samego sekretu. Przy przenosinach skopiuj
   dotychczasowy plik sekretu do nowego odbiornika albo wpisz w telefonie
   sekret nowego odbiornika. Przy pierwszej konfiguracji ustaw sekret
   odbiornika w tym wpisie. Niezgodny podpis daje odpowiedź `401`.
2. Dla certyfikatu samopodpisanego otwórz **More → Advanced → Server
   certificates**, wybierz host odbiornika, następnie **Trust this server’s
   certificate → Read**. Porównaj cały odcisk SHA‑256 z certyfikatem na
   serwerze i zatwierdź **Trust** po zgodności. Błąd
   `Trust anchor for certification path not found` wskazuje na brak zaufania
   w Life Dashboard. Po odnowieniu certyfikatu powtórz sprawdzenie odcisku.
3. Na stronie celu użyj **Send test** po zapisaniu adresu. Odpowiedź `204`
   potwierdza HTTPS i podpis. Próba wysyła wyłącznie sygnał testowy.
4. Wybierz **Sync Now** i w Pilocie otwórz **Aktywność → 24 godziny**.
   Sprawdź, czy przesunął się czas **Ostatnia synchronizacja z telefonu**.
   Czas **Ostatni pomiar w bazie** pochodzi z danych, a **Ostatni odczyt
   panelu** z pobrania widoku. Jeśli w bazie brakuje pomiarów z ostatnich 24 godzin,
   starsze okresy nadal mogą zawierać dane.

W zakładce **Health** włącz **Daily totals in payload** i wybierz metryki.
Dla tętna i SpO₂ wybierz domyślne **Every record**, żeby zachować identyfikatory
potrzebne do aktualizacji i usuwania. Przy przerwie w połączeniu aplikacja
kolejkuje wysyłki w granicach pojemności kolejki. Po wznowieniu porównaj
najnowszą próbę w **Logs** z czasem synchronizacji w Pilocie. **Send history**
może uzupełnić wcześniejsze dni dostępne dla aplikacji.
[Zaufanie do certyfikatu i synchronizacja](https://github.com/owen282000/life-dashboard-companion-app/blob/main/docs/usage.md#your-own-webhook) ·
[Kontrakt podpisu HMAC](https://github.com/owen282000/life-dashboard-companion-app/blob/main/docs/webhook.md#the-request)

Odbiornik jest przeznaczony dla jednej instalacji Life Dashboard. Po zmianie
telefonu albo reinstalacji aplikacji ustaw nowy sekret podpisu i zwiększ
`VENOM_SMART_HOME_ACTIVITY_SYNC_GENERATION` w środowisku odbiornika, na
przykład z domyślnego `0` do `1`. Zrestartuj odbiornik i zapisz nowy sekret
w telefonie. Zachowasz dotychczasową historię, a licznik nowej instalacji
będzie mógł rozpocząć się od początku.


### Dane do analizy lokalnej

Zachowaj pełny eksport Mi Fitness w katalogu dostępnym tylko właścicielowi,
poza checkoutem repozytorium. Eksport jest źródłem dla pól, które importer
jeszcze pomija, w tym przebiegu tras GPS. Kopię działającej bazy wykonuj
przez mechanizm SQLite Backup, który obejmuje także zatwierdzone wpisy
z dziennika.

Z katalogu głównego Venoma można ponownie wczytać archiwum do bazy aktualnego
profilu. Próbne uruchomienie wypisuje liczbę rekordów i pominiętych wierszy.

```bash
export PYTHONPATH=modules/venom-module-smart-life
.venv/bin/python -m venom_module_smart_home.activity_import archive /ścieżka/do/MiFitness --dry-run
.venv/bin/python -m venom_module_smart_home.activity_import archive /ścieżka/do/MiFitness
```

Baza `activity.sqlite3` przechowuje próbki oraz raporty dobowe z rozróżnieniem
źródła. Metryki z końcówką `_sample` to surowe zapisy lub przedziały. Mogą
nakładać się między telefonem a zegarkiem. Do dobowych zestawień kroków,
dystansu i kalorii używaj raportów oznaczonych polem `day`. `source_ref`
w szczegółach Mi Fitness pozwala grupować próbki według źródła bez użycia
identyfikatora urządzenia. `origin` jest pakietem aplikacji zapisującej pomiar
w Health Connect.

Import zachowuje m.in. temperaturę skóry z zegarka, skład ciała, obciążenie
treningowe, czasy aktywności, jakość oddychania podczas snu i dodatkowe pola
treningów. `breath_quality` to wynik Xiaomi. Niezależny pomiar `respiratory_rate`
z Health Connect ma jednostkę oddechów na minutę. `skin_temperature` z eksportu
Xiaomi, `skin_temperature_delta` i `body_temperature` z Health Connect zapisujemy
jako osobne metryki o różnych znaczeniach. Nowe typy z telefonu są zapisywane,
gdy aplikacja otrzyma je z Health Connect i ma włączoną wysyłkę danego typu.
Do analizy surowych pomiarów w Life Dashboard pozostaw **Every record**.


## Warunki zewnętrzne

Zakładka pokazuje pogodę, jakość powietrza oraz Słońce i Księżyc dla punktu
Bemowo (`52.24, 20.91`). Dane pogodowe i jakość powietrza pochodzą z modeli
dostępnych w Open-Meteo. Wartości historyczne pogody używają ECMWF IFS,
a dane jakości powietrza CAMS Europe. Zakres historyczny pokazuje dostępne
wartości i pozostawia luki w polach bez danych.

Otwarta zakładka może odświeżyć dane źródłowe najwyżej raz na 60 minut.
Po przerwie odczyt obejmuje dostępne dane z dzisiaj i wczoraj według
`Europe/Warsaw`. Zapis obejmuje warunki bieżące i minione oraz zdarzenia
astronomiczne dla dostępnych dni. Panel korzysta z lokalnej bazy
`data/modules/<scope>/smart_home/weather.sqlite3`, również po przejściowym
błędzie dostawcy. Czasy próbek godzinowych zapisuje w UTC.

### Tablica astronomiczna

Tablica wylicza lokalnie pozycje Słońca i Księżyca, zmierzchy, złotą i
niebieską godzinę oraz kolejne fazy. Suwak działa na punktach co pięć minut.
Pobrania bieżącej pogody nadal używają dotychczasowego limitu.

Po zainstalowaniu zależności modułu umieść efemerydę
[JPL DE440s](https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de440s.bsp) pod
`data/modules/<scope>/smart_home/de440s.bsp`. Na typowej instalacji lokalnej
`<scope>` to `dev`. Przy braku efemerydy panel może pokazać podstawowe
dane astronomiczne z zapisu pogodowego.

### Import starszych danych

W katalogu głównym Venoma uruchom import dla wybranego okresu. Podaj
datę początkową. Jeśli pominiesz datę końcową, import obejmie ostatnią
zakończoną dobę w strefie `Europe/Warsaw`.

```bash
PYTHONPATH=modules/venom-module-smart-life .venv/bin/python -m venom_module_smart_home.weather_import \
  --start 2026-01-01 --end 2026-01-31
```

Ponowny import tego samego zakresu uzupełnia brakujące wartości. Rekordy
są identyfikowane przez źródło i czas próbki. Plik bazy zawiera dane lokalnej instancji Venoma.

## Sprawdzanie powiązanych zmian Venoma w CI

CI modułu domyślnie pobiera gałąź `main` Venoma. Gdy otwarty PR modułu
zależy od osobnego PR-u Venoma, maintainer może ustawić zmienną repozytorium
`VENOM_CORE_PR_REF` na pełny SHA testowanego commita hosta. Zmienna jest
używana w przebiegach PR. Po scaleniu odpowiednich zmian w Venomie usuń ją,
aby następne PR-y znów sprawdzały aktualną gałąź `main`.


### Automatyzacje Venoma

Karta **Automatyzacje** w Smart Life i Pilocie odczytuje reguły z tej samej bazy
SQLite co sceny. Nowa reguła jest wyłączona. Włączona reguła zmiany stanu może
uruchomić istniejącą scenę przy zamkniętym panelu. Kolejnych uruchomień pilnuje
jeden wykonawca na bazę. Przebiegi obejmują przyczynę, źródło, wiek próbki,
potwierdzenie i ewentualny wynik przywrócenia. Zakończone przebiegi są usuwane
po 30 dniach przy kolejnym zakończeniu. Oczekujące przywracanie pozostaje w bazie.

API jest dostępne pod /api/v1/smart-home/automations. GET i POST operują na
bibliotece, PUT i DELETE pod /{id} wymagają bieżącej rewizji, /{id}/runs pokazuje
historię, a POST /{id}/simulate wykonuje tę samą ocenę wyzwalacza bez działania
na urządzeniu. Pusta symulacja odczytuje jedną aktualną próbkę. Aby sprawdzić
przejście, podaj tablicę obserwacji w kolejności pomiarów. W symulacji
historycznej czas każdej próbki jest traktowany jako czas jej odebrania.
Odczyt bieżący korzysta z rzeczywistego czasu źródła.

#### Dodatkowe oczyszczanie Xiaomi 4 Compact

Pod oczyszczaczem w smart-home.json można skonfigurować sekcję
purifier.automation. Poniższe wartości pokazują kształt konfiguracji.

    {
      "rpm": "sensor.purifier_rpm",
      "favorite_level": "number.purifier_favorite_level",
      "lan": {
        "host": "192.168.10.20",
        "xiaomi_id": 123456789,
        "token_file": "purifier-lan.token"
      },
      "allow_supervised": true,
      "allow_venom_timer": true
    }

Adres i numery encji należą do danej instalacji. Plik token_file jest w tym
samym katalogu konfiguracji i zawiera 16-bajtowy klucz parowania zapisany jako
32 znaki szesnastkowe. Ogranicz jego uprawnienia do właściciela procesu. Klient
LAN odpytuje zweryfikowane urządzenie o obroty, zasilanie, tryb i nastawę.
Jeśli zdefiniowano LAN, utrata tego połączenia oznacza niedostępność próbki.
Odczyt RPM przez HA zachowuje znacznik czasu encji. Zapis trybu i nastawy
nadal przechodzi przez skonfigurowane encje HA.

W formularzu wybierz spadek RPM oraz dodatkowe oczyszczanie na tym samym
urządzeniu. Zachowaj domyślne 60 sekund od potwierdzenia podbicia. Progi i czas
stabilizacji ustal z odczytów rzeczywistych cykli Auto. Cykl obrotów liczy
się tylko, gdy oczyszczacz jest włączony i pracuje w trybie Auto. Przed
podbiciem Venom jeszcze raz odczytuje zasilanie i tryb urządzenia. Jeden
harmonogram obsługuje odczyty, zapisane terminy wszystkich reguł i ponawianie
po przerwie. Zostawia dwie sekundy przerwy między cyklami odczytu, a między
nimi może obudzić się na najbliższy termin powrotu do Auto.

Przy włączonym allow_supervised i działającym odczycie LAN operator może otworzyć na pięć
minut próbę nadzorowaną, obserwując oczyszczacz. Zamknięcie próby kończy aktywne
podbicie z próbą potwierdzenia powrotu do Auto. Jeżeli połączenie zanikło,
Venom ponawia przywrócenie po odzyskaniu dostępu, o ile stan urządzenia nadal
odpowiada zapisanej sekwencji. Historia pokazuje przywracanie, które wymaga
sprawdzenia.

Ustaw allow_venom_timer dla urządzenia z działającym odczytem LAN i zapisem
trybu przez HA, aby umożliwić stałe włączenie reguły. Venom zapisuje termin
w bazie przed zmianą ustawień. Po potwierdzeniu podbicia odlicza ustawiony
czas. Po awaryjnym restarcie podejmuje odliczanie z bazy albo przywraca Auto
od razu, jeżeli termin minął. Przy planowym zatrzymaniu podejmuje próbę
zakończenia podbicia. Bez łączności oczyszczacz może dłużej pracować ręcznie.
Venom zachowuje oczekujące przywracanie i ponawia je po odzyskaniu dostępu.
Powrót do Auto ma pierwszeństwo, a odczyt z urządzenia potwierdza wynik.
Wyłączenie reguły kończy podbicie, za które nadal odpowiada Venom.

## Smart TV

Otwórz **Smart Life → Smart TV → Ustawienia** (`/smart-life?tab=smart-tv`). Wybierz posiadane platformy.
Opcjonalnie zaimportuj plik ocen. Ocena 1–10 działa jednym kliknięciem.
Możesz ją zmienić lub usunąć. Obejrzenie bez oceny wyklucza tytuł z nowych
propozycji i nie obniża rankingu podobnych filmów. Pilot obsługuje zapytania
`/dom smart tv` i „Co dziś obejrzeć?” z panelu operatora.

W sekcji **Oceń role** na karcie tytułu można wybrać dowolną osobę z dostępnej
obsady. Oceny ról są opcjonalne i niezależne od oceny filmu. Na preferencje
aktorów wpływają tylko oceny konkretnych występów. Można je zmieniać i usuwać
w Historii. Starsze wpisy mogą mieć skróconą obsadę do odświeżenia metadanych.

### Konfiguracja backendu

| Zmienna środowiskowa | Zastosowanie |
| --- | --- |
| `TMDB_READ_TOKEN` | Token API Read Access Token (Bearer) z [TMDB](https://www.themoviedb.org/settings/api). Potrzebny do synchronizacji, rozpoznawania CSV i sprawdzenia aktualnej oferty przed odtworzeniem. |
| `STREAMING_AVAILABILITY_KEY` | Opcjonalny bezpośredni klucz API Movie of the Night v4. Przy synchronizacji do 6 zapytań o [zmiany](https://docs.movieofthenight.com/resource/changes) i do 10 o szczegóły. Dodatkowo jedno zapytanie przy uruchamianiu tytułu. |
| `SMART_TV_CINEMA_SCENE` | Opcjonalny identyfikator istniejącej sceny Smart Life. Uruchomienie wymaga zaznaczenia opcji na karcie. |
| `SMART_TV_EMBEDDING_MODEL` | Opcjonalna ścieżka lokalnego modelu wielojęzycznego lub identyfikator w lokalnej pamięci Hugging Face. Wymaga dodatku `smart-tv-embeddings`. |
| `SMART_TV_LLM_MODEL` | Opcjonalna ścieżka lokalnego GGUF do analizy opisów. Wymaga dodatku `smart-tv-llm`. |

W profilu lokalnym wpisz do `.env.dev` zmienną `TMDB_READ_TOKEN=` z wartością
**API Read Access Token** bez prefiksu `Bearer`. Nie używaj zmiennych `NEXT_PUBLIC_*`
do kluczy. Po zmianie środowiska uruchom ponownie backend. Klucze pozostają po stronie
serwera. Przed włączeniem zewnętrznych usług sprawdź warunki licencji, retencji
i limit planu. [TMDB](https://developer.themoviedb.org/docs/faq) wymaga
atrybucji, a użycie komercyjne osobnej licencji. Dane o dostępności pochodzą
z [JustWatch przez TMDB](https://developer.themoviedb.org/reference/movie-watch-providers).
This product uses the TMDB API but is not endorsed or certified by TMDB.

W **Katalogu** i **Ustawieniach** możesz wstrzymać pobieranie w tle i wznowić je
od zapisanej strony. Bieżąca strona kończy się przed pauzą. Pauza obejmuje też
zaplanowaną synchronizację, pozostaje po restarcie i nie blokuje ręcznych działań.
Statystyki pokazują wszystkie tytuły w bazie, także poza aktualną ofertą.
„Dodano dziś” liczy zapisane po raz pierwszy od północy w Warszawie tytuły
nadal obecne w bazie. Licznik żądań TMDB uwzględnia próby i ponowienia od
wdrożenia licznika. Trafienia w cache nie zwiększają licznika.

Panel pobiera po 18 tytułów z lokalnego katalogu. „Pokaż więcej” pobiera
następną stronę z SQLite. Wszystkie operacje Smart TV w tym środowisku
współdzielą limit 5 prób TMDB na sekundę. Skanowanie zachowuje dodatkowy
limit 1 próby na sekundę. Po HTTP 429 wszystkie operacje wstrzymują zapytania
na minimum 15 minut lub dłużej zgodnie z Retry-After. Blokada przetrwa restart.

Wykresy obejmują 7 lub 30 dni według czasu warszawskiego. Liczba dodanych
tytułów uwzględnia pozycje nadal w bazie. Historia żądań obejmuje zachowane
dane, a błędy są liczone od wdrożenia tej funkcji.

Podczas skanowania po 24 godzinach Venom sprawdza samą dostępność, jeśli
ma komplet metadanych sprzed mniej niż 7 dni. Po tygodniu pobiera pełne
szczegóły przy kolejnym sprawdzeniu. Ogranicza to ilość przesyłanych danych.

Po zmianie oceny Venom przelicza dopasowanie. Uzasadnienie może wskazać
do dwóch ocenionych produkcji oraz wspólnych twórców, aktorów lub motywy.

### Dane i ograniczenia

- Jeden wspólny profil zaufanych operatorów na środowisko w `smart_tv.sqlite3`.
  Eksport JSON oraz usunięcie profilu są w ustawieniach. Usunięcie obejmuje
  historię, oceny, listę, platformy i lokalny katalog.
- CSV UTF-8 do 4 MiB i 10 000 wierszy. Obsługiwane są IMDb (Const, Your Rating)
  oraz [Filmweb2Letterboxd](https://github.com/JSerwatka/Filmweb2Letterboxd)
  (Title, Year, Rating10, WatchedDate). Dla „Chcę zobaczyć” zaznacz tryb listy.
  Niejednoznaczne pozycje trafiają do raportu. Przy błędzie zostają ukończone
  partie po 10 wierszy. Ponowny import scala rekordy i chroni lokalne oceny.
- TMDB otrzymuje zapytania katalogowe, tytuły lub identyfikatory dopasowywanych
  produkcji. Oceny i wektory pozostają lokalne. Plakaty pobiera przeglądarka.
  Domyślnie działa lokalny ranking na podstawie cech i słów z opisu. Modele
  opcjonalne nie są pobierane automatycznie. Po wymianie modelu pod tą samą
  ścieżką zrestartuj backend i odśwież katalog.
- Smart TV przechowuje katalog, szczegóły tytułów i wyniki wyszukiwania w SQLite.
  Przez 24 godziny ponowne odświeżenie i zapis tego samego zestawu platform
  korzystają z lokalnego katalogu. Zmiana zestawu pobiera nowe propozycje.
  Lista dostawców jest ważna 7 dni. Pamięć wyszukiwania i dopasowań IMDb
  mieści 512 ostatnich zapytań, w tym puste wyniki. Każdy wpis jest ważny
  24 godziny. Odczyt nie przedłuża
  ważności danych. Zgłoszona zmiana oferty oraz odtwarzanie na TV wymuszają
  sprawdzenie danego tytułu. Usunięcie profilu czyści pamięć podręczną.
- Po pierwszych propozycjach backend w tle przegląda kolejne strony filmów
  i seriali dla wybranych platform PL. Pobiera maksymalnie jedno żądanie
  na sekundę z przerwą 15 sekund między stronami. Przy odpowiedzi 429 czeka
  co najmniej 15 minut i respektuje dłuższe Retry-After w sekundach. Postęp
  zapisuje w SQLite. Dzieli zakresy dat od 1870 roku do dziś przy 500 stronach.
  Kolejny przebieg rusza najwcześniej dobę po rozpoczęciu poprzedniego.
  Braki w danych TMDB i zmiany kolejności wyników mogą powodować pominięcia.
  Raz na dobę odświeża też popularne tytuły oraz do 10 najdawniej sprawdzanych
  pozycji z listy. Działa również przy zamkniętym panelu, bez powiadomień.
  Opcjonalny kanał Movie of the Night sprawdza do dwóch stron nowych,
  usuniętych i zmienionych ofert na kategorię. TMDB weryfikuje je dla PL.
  Dodane oferty kwalifikują się do Nowości przez 7 dni pod warunkiem aktualności.
  To ograniczony przegląd, który może pominąć część zmian dużych katalogów. Po 48 godzinach nieodświeżona
  oferta przestaje kwalifikować się do rekomendacji. Zapisane tytuły pozostają.
  Uwzględniane są tylko oferty PL typu `flatrate` i `free`.
- W **Katalogu** wpisz np. „film o kosmosie do 90 minut” i wybierz **Poleć podobne**.
  Limit czasu dotyczy filmu lub odcinka. Brak danych o długości wyklucza
  pozycję z wyniku z limitem. Zapytanie nie zmienia profilu.
- Karta steruje pierwszym telewizorem z panelu, przez skonfigurowane aplikacje
  i uprawnienia Home Assistant. Linki do tytułów wymagają zgodnego dostawcy,
  danych z opcjonalnego API i encji Android TV Remote. Bez linku otwierana jest
  sama aplikacja. Przyjęcie polecenia przez HA nie potwierdza odtworzenia.
  Obejrzenia oznacza użytkownik lub import. Scena nie przywraca automatycznie
  stanu oświetlenia po seansie.

### Tętno z Mi Fitness przez domowe Wi-Fi

[Inwentaryzacja Windows i harmonogram po stronie Venoma](WINDOWS.md).

Odbiornik działa na Windows z Android SDK, Pythonem 3.13 (py.exe) i aktywnym
profilem dev w Ubuntu-Venom. Wymaga sparowanego ADB i Mi Fitness 3.60.0i.
Wyszukaj „debug” na Xiaomi i otwórz bezpośrednio „Debugowanie bezprzewodowe”.
Łącze z telefonem może wyświetlić ten ekran. Nie służy do przesyłania tętna.

Przy pierwszej instalacji po wykonaniu kopii bazy skopiuj pliki z tools
do lokalnego katalogu Windows. Podłącz przez USB tylko właściwy telefon.
Uruchom Install-HeartRate.ps1, aby przypisać jego identyfikator.
Przy istniejącej instalacji pomiń ten krok. W Windows PowerShell wykonaj
z katalogu skryptów przy aktywnym domowym Wi-Fi i sparowanym ADB

```powershell
$sync = "$env:LOCALAPPDATA\Venom\SmartLifeUSB\Sync-HeartRate.ps1"
& $sync -EnrollWifi
.\Enable-HeartRateWifi.ps1
```

Po aktualizacji czytnika z tego wydania włącz harmonogram znacznikiem
`phone-wifi.enabled` w katalogu danych dev zgodnie z [instrukcją](WINDOWS.md).
Uruchom API. Windows nie potrzebuje cyklicznych zadań USB ani Wi-Fi.
Wcześniejsze zadania są wyłączane przy instalacji czytnika Wi-Fi.

Na przypisanym prywatnym profilu Wi-Fi (192.168.1.0/24) skrypt sprawdza
zapisany adres, szuka usługi TLS przez mDNS i korzysta z pamięci sąsiadów
Windows, porównując skrót adresu sprzętowego. Potwierdza identyfikator telefonu
przed i po odczycie. Przy zmianie adresu i niedostępnym mDNS telefon musi być
widoczny w pamięci sąsiadów pod tym samym adresem sprzętowym. W razie potrzeby
sprawdź parowanie ADB i adres w polu „Adres IP i port” na Xiaomi.

W Smart Life → Aktywność użytkownika widać wynik próby, czas, liczbę próbek,
nowe wpisy i konflikty. Po 35 minutach bez raportu pojawia się ostrzeżenie.
Raport heart-rate-status.json
w katalogu danych modułu nie zawiera identyfikatorów telefonu ani wartości tętna.
Czas sprawdzenia nie oznacza czasu ostatniego pomiaru. Zsynchronizuj zegarek
z Mi Fitness, aby aplikacja zapisała dostępne próbki w rotujących logach HrItem.
Dla tej wersji wartość hr jest dzielona przez 5. Po aktualizacji sprawdź format.
Źródło mi_fitness zachowuje wspólny identyfikator usb-hr dla obu połączeń.
Importer pomija istniejące pomiary i konflikty w tej samej sekundzie UTC.

### Import wielu pomiarów Mi Fitness

Harmonogram Smart Life co 15 minut obsługuje tętno, tętno spoczynkowe, SpO₂,
stres, kroki, dystans, kalorie aktywne, obciążenie treningowe, temperaturę
ciała i skóry, wagę, stanie i sen.
Logi są częściowe. Nie zapewniają całej historii, tras GPS ani szczegółów treningu.
Próbki ruchu telefonu i zegarka są odrębne. Nie należy dodawać ich do sum dobowych.
W szczegółach importu kreska oznacza brak pomiaru lub podstawy do porównania.
Pokrycie pokazuje liczbę przedziałów lub próbek Health Connect z ostatnich 72 godzin
z odpowiednikiem czasowym w logach, podzieloną przez ich liczbę w Health Connect.
Nie potwierdza zgodności wartości. Tabela activity_phone_checks zachowuje pierwszy
raport liczbowy z każdego kwadransa. Przed wyłączeniem źródła należy porównać
pełne dni, wartości i braki. Brak danych w logach nie usuwa pomiarów z bazy.

### Venom Health Pilot 0.5 i kontrola źródeł

Pilot na Androidzie udostępnia wyłącznie sparowanej powłoce ADB odczyt migawki
Health Connect z 72 godzin. Każdy komputer dopuszczony do ADB może ją odczytać.
Aplikacja nie używa Internetu, własnego harmonogramu ani plików z pomiarami.
Działające API Smart Life pobiera przez czytnik Windows migawkę i logi Mi Fitness.

Źródła klienta znajdują się w `tools/health-pilot`. W Windows ustaw `JAVA_HOME`
na JDK 17 i `ANDROID_HOME` na katalog Android SDK z platformą 35 oraz Build Tools
35.0.1. Skrypt używa lokalnego klucza debug Android Studio z `~/.android/debug.keystore`.
W katalogu klienta uruchom `.\build.ps1`, następnie `adb install -r Pilot.apk`
na sparowanym telefonie z Androidem 14 lub nowszym. Aktualizacja wymaga tego samego
klucza. Otwórz Venom Health Pilot na telefonie i zatwierdź dostęp w Health Connect.
Do działania potrzebny jest odczyt wybranych typów danych i odczyt w tle.

Podczas porównania Pilot dopisuje brakujące próbki. Identyfikatory Health Connect
są wspólne z Life Dashboard, a dla tętna identyfikator zawiera czas w milisekundach.
Life Dashboard nadal dostarcza sumy dobowe i korekty. Liczników z obu kanałów
nie należy sumować. W Smart Life → Aktywność użytkownika → Źródła i synchronizacja
są ostatnie raporty. Tabela activity_reader_checks przechowuje raporty porównawcze
bez wartości pomiarów. Pole absent wskazuje wcześniejsze wpisy Health Connect,
których nie zwróciła bieżąca migawka. Zmienne sumy dzisiejsze mają status provisional.

Po pobraniu własnego eksportu Xiaomi należy umieścić rozpakowane tabele
hlth_center*.csv bezpośrednio w data/modules/dev/smart_home/xiaomi-inbox
w głównym katalogu Venoma. Jeden eksport naraz. Zadanie sprawdza pliki po co
najmniej minucie stabilności i pomija niezmienione zestawy. Nie pobiera danych
z konta Xiaomi. Archiwum pozostaje odrębnym źródłem serii historycznych.

### Rytm dnia w Aktywności użytkownika

Zadanie Wi-Fi pobiera także wybrane zdarzenia systemowe Androida przez ADB.
Filtr na telefonie pozostawia wyłącznie godzinę i rodzaj zmiany ekranu lub blokady.
Przesyłana jest też strefa czasowa do przeliczenia godzin na UTC. W bazie
`activity.sqlite3` tabela `screen_events` przechowuje tylko czas UTC w sekundach
i typ zdarzenia. Ta sama para jest zapisywana raz. Dane są lokalne i prywatne.
Odczyt nie uruchamia dodatkowej usługi. Po długiej przerwie Android może już
nie udostępniać starszych zdarzeń. Czas ekranu obejmuje zakończone sesje
w ostatnich 24 godzinach. Ukrycie blokady jest przybliżeniem odblokowania.

Sześć kart ma własne zakresy, niezależne od wykresów. Widok archiwum je ukrywa.
Dla każdego dnia wybierana jest najdłuższa sesja snu według dnia zakończenia.
Rozrzut godzin oznacza najmniejszy przedział na tarczy zegara obejmujący
zarejestrowane godziny w ciągu 7 dni. Tętno i saturacja pochodzą z Health Connect,
stres z Mi Fitness. Przerwy między przedziałami z krokami mogą wynikać z braku
pomiarów. Pomijane są przerwy przecinające ostatnią sesję snu. Nawyki porównują
sumy kroków Health Connect z ostatnich 28 zakończonych dni, pomijając dni bez danych.


## Mapa H40

Na karcie odkurzacza w Smart Life lub Pilocie wybierz **Mapa domu**. Otwarcie okna pobiera plan raz, bez uruchamiania sprzątania. W szczegółach urządzenia nadal działa **Pobierz mapę**. Przycisk **Odśwież mapę** pobiera kolejny zapis z chmury Xiaomi. Godzina oznacza czas pobrania. Pozycja, stacja i trasa pochodzą z tego samego zapisu, więc mogą być starsze od statusu robota w Home Assistant. Trasa może być pusta. To plan mieszkania, bez historii wszystkich przejazdów i surowych skanów LiDAR.

- Wybierz pokój na planie lub pod nim, żeby go przybliżyć. Ponowne wybranie tego pokoju lub **Cały plan** resetuje widok. Po powiększeniu przeciągnij plan palcem lub myszą. **Trasa** ukrywa lub pokazuje ślad. Żadna z tych czynności nie wysyła poleceń do odkurzacza.
- Odczyt działa dla standardowych encji Xiaomi Home H40. Endpoint operatora `GET /api/v1/smart-home/devices/{entity_id}/map` korzysta z konfiguracji dozwolonych urządzeń oraz referencji `map_obj_name_p_10_1`. Zwraca plan z nagłówkiem `private, no-store`. Dostęp operatora do panelu obejmuje też prywatny plan mieszkania.
- `GET /api/v1/smart-home/devices/{entity_id}/map/spatial` korzysta z tej samej autoryzacji i jednokrotnego odczytu. Zwraca dokument Spatial Memory ze `schema_version: 1` oraz identyfikatorem i rewizją źródła. `created_ms` to czas pobrania, czas pomiaru pozostaje nieznany. Układ jest indeksowany w komórkach, a surowy krok, początek, kody siatki i nazwy stref pozostają w metadanych. Klasy zajętości mają wartość `-1` (nieznana) do czasu fizycznej kwalifikacji skali i legendy. Warstwy robot, dock, room_centers i route są opcjonalne i mają współrzędne tego samego planu. Rewizja zmienia się wraz z zawartością; jeśli dostawca nie podaje `map_id`, identyfikator eksportu odnosi się do bieżącego slotu, bez gwarancji tożsamości piętra po ponownym skanie. Eksport jest odczytem na żądanie z nagłówkiem `private, no-store`.
- Wymagane są zależności modułu z `pyproject.toml`, w tym `requests` i `pycryptodome`. Odczyt wykorzystuje fragmenty [xiaomi-vac](https://github.com/letitbe-dull/xiaomi-vac) na [licencji MIT](../../venom_module_smart_home/xiaomi/LICENSE). Nie instaluj drugiej integracji w HA. Sterowanie pozostaje w Xiaomi Home przez Home Assistant.
- Zaloguj się jednokrotnie, a następnie tylko po wygaśnięciu lub cofnięciu sesji. W Ubuntu-Venom jako `ubuntu` uruchom poniższe polecenia.

```bash
cd /home/ubuntu/venom/modules/venom-module-smart-life
/home/ubuntu/venom/.venv/bin/python -m venom_module_smart_home.xiaomi.session
```

Otwórz wskazany plik QR lokalnie. W Windows znajdziesz go pod ścieżką `\\wsl.localhost\Ubuntu-Venom\home\ubuntu\.config\venom\xiaomi-map\login-<identyfikator>.png`. Użyj nazwy wypisanej przy bieżącej próbie. Zeskanuj go w Xiaomi Home przez **+ → Skanuj**, używając konta właściciela robota. Potwierdź własne logowanie. Kod jest tymczasowy. Nie udostępniaj go ani pliku sesji. Ponowne logowanie zastępuje poprzednią sesję.

Sesja znajduje się poza repozytorium w `~/.config/venom/xiaomi-map/session.json` (katalog 700, plik 600). Plik zawiera tokeny konta w postaci jawnej, bez hasła. Aplikacja próbuje odnowić sesję podczas pobierania na żądanie. Nie ma harmonogramu ani dodatkowego procesu. Aby odłączyć konto lokalnie, uruchom powyższe polecenie Pythona z opcją `--disconnect`. Ta operacja usuwa plik sesji i jest synchronizowana z zapisem odnowionych tokenów. W razie potrzeby cofnij także autoryzację po stronie Xiaomi. Mapa nie jest archiwizowana przez moduł.
