# Parkeerwacht Brugge

Kaart van parkeerverboden en afgesloten straten in Brugge, met pushmeldingen op je gsm
als er hinder gepland wordt op de plek waar je auto staat (of thuis, werk...).

Werkt ook als je op reis bent en je pc uit staat: de controle draait elk uur gratis in de cloud (GitHub).

## Hoe het werkt

```
GIPOD (open data, Vlaanderen)
        │  elk uur
        ▼
GitHub Actions ── scripts/fetch_and_notify.py ──► ntfy ──► pushmelding op je gsm
        │
        ▼
GitHub Pages: docs/index.html + data.json  ◄── jij opent de kaart op je gsm
        ▲
        └── "Mijn auto staat hier" bewaart je plek versleuteld als GitHub-secret
```

- **Bron:** GIPOD-collectie `HINDER`. Elk item zegt expliciet `Parkeerverbod`, `Geen doorgang voor gemotoriseerd verkeer`, enz.
- **Meldingen** komen bij: een nieuw parkeerverbod of een nieuwe afsluiting in je eigen straat, een wijziging daarvan, en een herinnering 36 uur voor de start.
- **Kosten:** 0 euro. GitHub (publieke repo), GitHub Pages en ntfy.sh zijn gratis.

## Installatie (ongeveer 20 minuten, eenmalig)

### 1. ntfy op je gsm
1. Installeer de app **ntfy** (Android: Play Store / F-Droid, iPhone: App Store).
2. Bedenk een **lange, willekeurige topicnaam**, bv. `parkeerwacht-k7Qm29xLp4`. Iedereen die de naam kent, kan je meldingen lezen, dus hou hem geheim.
3. Tik in de ntfy-app op **+** en abonneer je op die topic (server: `ntfy.sh`).

### 2. GitHub-repository
1. Maak een gratis account op github.com (als je er nog geen hebt).
2. Maak een **nieuwe publieke repository**, bv. `parkeerwacht`.
3. Upload de inhoud van deze map (`scripts/`, `docs/`, `.github/workflows/update.yml`, `README.md`) via *Add file → Upload files*.
   Let op: de map `.github` is soms verborgen in Verkenner. Zet "Verborgen items" aan.
4. **Settings → Pages → Source: "GitHub Actions"**.
5. **Settings → Secrets and variables → Actions**:
   - tab *Secrets* → **New repository secret**: naam `NTFY_TOPIC`, waarde: je topicnaam uit stap 1.
   - De app maakt de secret `WATCH_LOCATIONS` zelf aan. Zet je plekken nooit bij *Variables*: die zijn leesbaar in de publieke logboeken.
6. **Actions**-tab → workflow *Parkeerwacht* → **Run workflow**. Na 2 à 3 minuten staat je kaart op
   `https://<jouw-gebruikersnaam>.github.io/parkeerwacht/`.

### 3. Token zodat de app je auto-locatie kan doorgeven
1. GitHub → je profielfoto → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. *Repository access*: **Only select repositories** → `parkeerwacht`.
3. *Permissions → Repository permissions*:
   - **Secrets: Read and write** (om je plekken versleuteld te bewaren)
   - **Actions: Read and write** (voor de knop "Nu laten controleren")
4. Kies een vervaldatum (bv. 1 jaar) en kopieer het token.
5. Open je kaart op je gsm → **⚙** → vul `gebruikersnaam/parkeerwacht` en het token in → **Opslaan**.

Tip: voeg de kaart toe aan je startscherm (Chrome: menu → *Toevoegen aan startscherm*, Safari: deel-knop → *Zet op beginscherm*).

## Gebruik

- **Parkeren:** tik op **Mijn auto staat hier** (of **Auto op kaart** als je al weg bent), controleer de plek en tik op **Bewaren**. Met **Annuleren** verandert er niets.
- **Weggereden:** tik bij je auto op **Auto is weg**. Je krijgt dan geen meldingen meer voor die plek.
- **Vaste plek:** **Vaste plek** voor thuis of werk. Alles staat samen onder **Mijn plekken**, met bij elke plek een knop **Toon** en **Wis**.
- **Filters:** Nu / Morgen / 7 dagen / Alles, en per soort hinder.

## Lokaal testen

```powershell
cd parkeerwacht
$env:DRY_RUN="1"; python scripts/fetch_and_notify.py
python -m http.server 8765 --directory docs
```

Met `DRY_RUN=1` worden meldingen enkel getoond, niet verstuurd. Met `OFFLINE=1` gebruikt het script de bestaande `docs/data.json`.

## Goed om te weten

- **Geen garantie.** Alleen vergunde en in GIPOD geregistreerde hinder staat erin. Uit een meting (december 2026)
  bleek dat ongeveer 90% van de korte politievergunningen minstens 2 dagen vooraf in GIPOD staat en ongeveer 10% pas minder dan 24 uur vooraf.
  Het bord op straat blijft juridisch geldig.
- **Eigen straat.** De app volgt je eigen straat, standaard tot 100 m voor en achter je plek (instelbaar via ⚙). Hinder in een zijstraat telt niet mee.
  Stopt je straatnaam, dan stopt ook het stuk dat gevolgd wordt. Is er geen straat in de buurt, dan geldt een cirkel van 50 m.
- **GitHub schakelt geplande workflows uit** na 60 dagen zonder activiteit in de repo. Je krijgt daar vooraf een mail over.
  Eén klik op "Enable workflow" (of een kleine wijziging in de repo) volstaat.
- **Privacy:** je locaties staan versleuteld als repository-secret en komen niet in de logboeken, de meldstatus in de Actions-cache bevat alleen onleesbare afdrukken,
  en je token alleen in de browser van je gsm. `data.json` is publiek, maar bevat alleen open GIPOD-data.
- **Bron:** GIPOD, Digitaal Vlaanderen. Hergebruik onder de licentievoorwaarden van GIPOD-open data.
