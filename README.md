# Blunit FX Netter (PoC)

Proof of Concept (PoC) pro interní Netting & Market Maker engine směny měnového páru EUR/CZK.

Systém demonstruje vnitřní netting a internalizaci klientských FX směn na sběrném účtu (omnibus account) bez nutnosti odesílat každý klientský pokyn na externí trh. Zisk tvoří vybraný spread z klientských transakcí. Tržní riziko je řízeno sledováním čisté otevřené pozice (**Net Open Position - NOP**) a automatickým zajišťováním (**Auto-Hedging**) na mezibankovním/externím trhu při dosažení stanoveného limitu.

Systém podporuje jak rychlou syntetickou simulaci, tak **plný backtest na skutečných historických kurzech EUR/CZK** (4hodinové svíčky H4) s možností volby počátku a konce testu, exportem výsledků do CSV a **interaktivním webovým dashboardem** pro vizualizaci a řízení.

---

## Klíčové vlastnosti

1. **Reálná tržní data (H4 svíčky):**
   - Podpora načítání historických kotací z CSV (`fxdata/eurczk-h4-bid-2017-01-02-2026-10-15.csv`).
   - Přesná časová filtrace podle počátku (`--start-date`) a konce testu (`--end-date`).
2. **Dynamický Pricing Model:**
   - Každý obchod se oceňuje podle aktuálního tržního kurzu dané svíčky v čase exekuce.
   - Klientský spread (`spread_pct`, výchozí 0.40 %, tj. půl-spread 0.20 % na každé straně).
   - Klient nakupuje EUR za Ask (`mid * (1 + spread/2)`), prodává EUR za Bid (`mid * (1 - spread/2)`).
3. **Interní netting pokynů:**
   - Klientské toky jsou uspokojovány ze sběrného účtu a přirozeně se vzájemně nettingují.
4. **Auto-Hedging (Risk Management):**
   - Jakmile absolutní hodnota `|NOP| >= HEDGE_LIMIT` (výchozí 10 000 EUR), engine provede hedge obchod na externím trhu za aktuální tržní kurz dané svíčky, čímž vynuluje NOP na 0 EUR.
5. **Detailní ledger & CSV export:**
   - Každá klientská i hedge transakce zaznamenává přesný čas, objem, kurz, vybraný spread, zůstatky obou měn, NOP a průběžné Mark-to-Market PnL.
   - Možnost exportu do CSV souboru i přímého výpisu do konzole.
6. **Interaktivní Web Dashboard:**
   - Prohlížení a konfigurace simulací v reálném čase prostřednictvím webového rozhraní (Streamlit & Plotly).
   - Vizuální KPI karty, grafy vývoje zisku, sledování NOP s body hedgingu a interaktivní tabulka ledgeru.

---

## Architektura projektu

```text
blunit-fx-netter/
├── fxdata/
│   ├── eurczk-h4-bid-2017-01-02-2026-10-15.csv  # Skutečná historická data EUR/CZK (2017-2026)
│   ├── eurczk-h4-bid-2000-01-03-2026-10-15.csv  # Dlouhá řada EUR/CZK (2000-2026, ČNB + H4)
│   ├── eurusd-h4-bid-2000-01-03-2026-10-15.csv  # Historická řada EUR/USD (2000-2026, ČNB)
│   ├── annual_backtests_2000_2024.csv            # Agregované roční výsledky za 25 let
│   ├── backtest_2025.csv                         # Výsledky backtestu za rok 2025
│   └── simulation_results.csv                    # Vygenerovaný detailní CSV výstup
├── src/
│   └── blunit_fx/
│       ├── __init__.py      # Exportované API balíčku
│       ├── data_loader.py   # Načítání, filtrace a párové zarovnání svíček z CSV
│       ├── models.py        # Datové třídy (CurrencyPair, ClientOrder, TradeRecord, HedgeTrade, AccountState)
│       ├── pricing.py       # PricingModel (EUR/CZK, EUR/USD, syntetický USD/CZK, skewing)
│       ├── engine.py        # NetterEngine (tří-měnový omnibus účet, EUR-Hub USD hedging, časové pojistky)
│       └── simulator.py     # SimulationRunner s podporou hustých, řídkých i multi-měnových toků
├── tests/
│   ├── __init__.py
│   └── test_engine.py       # Kompletní testovací sada (22 unittest testů)
├── scripts/
│   ├── build_h4_dataset.py       # Sestavení H4 datasetu EUR/CZK (2017-2026)
│   ├── build_full_2000_2026.py   # Sestavení 25letého datasetu EUR/CZK z archivu ČNB
│   ├── build_eurusd_dataset.py   # Stažení a sestavení historického EUR/USD datasetu ČNB
│   ├── backtest_2000_2024.py     # Dávkový 25letý backtest
│   ├── backtest_usd_comparison.py# Srovnávací backtest EUR Hub vs. přímý USD/CZK
│   └── fetch_all_data.py         # Pomocný skript pro stahování dat
├── app.py                   # Interaktivní webový dashboard (Streamlit + Plotly)
├── main.py                  # CLI vstupní bod simulátoru
├── BROKER_RFP_vB.md         # Technické a obchodní zadání pro EU/EEA hedging brokera (Vrstva B)
├── MANAZERSKE_SHRNUTI.md    # Manažerské shrnutí, 25letý backtest a parametry USD rozšíření
├── pyproject.toml           # Konfigurace balíčku
├── requirements.txt         # Závislosti projektu (streamlit, plotly, pandas)
├── .gitignore
├── GEMINI.md                # Směrnice asistenta
└── README.md                # Tato dokumentace
```

---

## Požadavky a instalace

- **Python 3.10+**
- Jádro systému využívá **čistou standardní knihovnu Pythonu** (žádné povinné externí knihovny pro běh CLI jádra).
- Pro spuštění webového dashboardu a pokročilou analýzu nainstalujte závislosti:
  ```bash
  pip install -r requirements.txt
  ```

---

## Spuštění webového dashboardu

Interaktivní webové rozhraní spustíte příkazem:

```bash
streamlit run app.py
```
*(Při použití lokálního virtuálního prostředí: `./.venv/bin/streamlit run app.py`)*

Dashboard nabízí:
- Volbu časového intervalu (přednastaveno na rok 2025 nebo 2023, případně vlastní rozsah).
- Dynamickou úpravu spreadu, limitu NOP a frekvence klientských pokynů.
- **Risk Cockpit & Semafor řízení rizik:** Třízónové řízení expozice (Zelená / Žlutá / Červená zóna) dle Basel III standardů.
- **Kvantitativní metriky tržního rizika:** Denní Value at Risk (VaR 95 % a VaR 99 %) a 10letý stresový test (max historický šok).
- **Oportunistický hedging (Tržní časování):** Inteligentní odbourávání inventáře v Zóně 2 při dosažení příznivého tržního kurzu (lokální cenové extrémy) před zásahem havarijního limitu.
- **Nízkofrekvenční režim toku (Sparse Flow):** Přepínač mezi vysokofrekvenčním tokem a reálným firemním provozem s řídkými příchody obchodů (např. 1 obchod za 2–5 dní).
- **Časové pojistky (Position Aging & Time-Stop):** Ochrana proti stárnutí pozice a kumulaci tržního driftu (automatické vyrovnání NOP po uplynutí nastaveného limitu hodin).
- **Dynamický Time-Decay:** Postupný útlum oportunistického prahu a $k$-parametru v čase pro hladší likvidaci inventáře.
- **Páteční zploštění (Weekend Flattening):** Automatická redukce pozice v pátek v 16:00 UTC pro eliminaci víkendového gap risku a swapových nákladů.
- **Dělení velkých objednávek (Block Order Split):** Okamžité částečné zajištění nadlimitních klientských tiketů na mezibankovním trhu.
- **Rozšíření o USD (EUR Hub):** Kótování `EUR/CZK`, `EUR/USD` a syntetického `USD/CZK` s křížovým nettingem ve společné peněžence (`EUR`, `USD`, `CZK`) a levným čištěním dolarové expozice přes `EUR/USD` místo přímého `USD/CZK`.
- **Cenové vychylování (Inventory Skewing):** Algoritmické posouvání klientských kurzů podle stavu sběrného účtu pro přirozený rebalancing.
- **Částečný hedging:** Možnost volby mezi kompletním vynulováním (0 EUR) a částečným dorovnáním (50 % limitu) pro zachování nettingové kapacity.
- Okamžitý přepočet KPI (obrat, míra internalizace, čistý MtM zisk, detailní rozpad hedgů podle typů).
- Interaktivní grafy kumulativního zisku a křivky NOP s vyznačenými zónami a rozlišením oportunistických, časových (Time-Stop), víkendových a havarijních zásahů.
- Filtrovatelný ledger transakcí a tlačítko pro stažení výsledného CSV.

---

## Příklady spuštění simulace

### 1. Spuštění na reálných datech s definovaným počátkem a koncem testu
```bash
python3 main.py --start-date 2023-01-01 --end-date 2023-12-31
```

### 2. Spuštění s optimalizovaným škálováním a oportunistickým hedgingem
```bash
python3 main.py --start-date 2025-01-01 --end-date 2025-12-31 --hedge-limit 25000 --hedge-target-ratio 0.5 --skew-factor 0.0005 --opportunistic-hedge
```

### 3. Spuštění s výpisem jednotlivých obchodů a zůstatků do formátu CSV
```bash
python3 main.py --start-date 2024-01-01 --end-date 2024-01-31 --print-csv --csv-limit 30
```

---

## Dostupné CLI argumenty

| Přepínač | Výchozí hodnota | Popis |
| :--- | :--- | :--- |
| `--data-file` | `fxdata/eurczk-h4-bid-2017-01-02-2026-10-15.csv` | Cesta k souboru s reálnými historickými kurzy |
| `--start-date` | `None` (celé období) | **Počátek testu** (např. `2023-01-01` nebo `2023-01-01 00:00:00`) |
| `--end-date` | `None` (celé období) | **Konec testu** (např. `2023-12-31`) |
| `--orders-per-candle` | `1` | Počet generovaných klientských objednávek na jednu svíčku |
| `--spread` | `0.004` | Klientský spread (0.004 = 0.40 %, půl-spread 0.20 %) |
| `--hedge-limit` | `25000.0` | Limit NOP v EUR pro spuštění havarijního auto-hedgingu |
| `--hedge-target-ratio` | `0.5` | Cílový poměr rezervy po hedgi (0.0 = reset na 0 EUR, 0.5 = redukce na 50 % limitu) |
| `--skew-factor` | `0.0005` | Intenzita cenového vychylování inventáře (5 bps při 100 % limitu) |
| `--opportunistic-hedge` | `False` | Aktivuje tržně časovaný hedging inventáře v Zóně 2 |
| `--opportunistic-threshold` | `17500.0` | Prahová hodnota NOP v EUR pro aktivaci oportunistického časování |
| `--timing-window` | `20` | Klouzavé okno tržních kotací pro výpočet časovacího indikátoru |
| `--timing-k` | `0.75` | Násobek směrodatné odchylky pro potvrzení cenového extrému |
| `--max-holding-hours` | `None` (vypnuto) | Maximální počet hodin držení otevřené pozice před spuštěním Time-Stop hedge |
| `--time-decay` | `False` | Aktivuje postupný útlum oportunistického prahu a citlivosti $k$ v čase |
| `--weekend-flatten` | `False` | Aktivuje zploštění pozice v pátek v 16:00 UTC před víkendem |
| `--weekend-flatten-threshold` | `5000.0` | Maximální povolený NOP v EUR přes víkend |
| `--large-order-threshold` | `None` | Objemový práh v EUR pro okamžité rozdělení velkého pokynu (Block Split) |
| `--enable-usd` | `False` | Aktivuje tří-měnový režim (`EUR/CZK`, `EUR/USD`, `USD/CZK`) přes EUR Hub |
| `--eurusd-file` | `fxdata/eurusd-h4-bid-2000-01-03-2026-10-15.csv` | Cesta k historickým svíčkám `EUR/USD` |
| `--usd-hedge-limit` | `15000.0` | Limit NOP v USD pro spuštění zajištění přes `EUR/USD` |
| `--export-csv` | `fxdata/simulation_results.csv` | Cesta pro uložení kompletního CSV výstupu |
| `--print-csv` | `False` | Vypíše CSV výstup přímo do konzole |
| `--csv-limit` | `None` (vše) | Maximální počet řádků vypsaných do konzole při `--print-csv` |
| `--seed` | `42` | Seed náhodného generátoru |
| `-v`, `--verbose` | `False` | Podrobné logování průběhu v reálném čase |

---

## Formát CSV výstupu (Sloupce)

Vygenerovaný CSV soubor (`fxdata/simulation_results.csv`) obsahuje chronologický záznam všech transakcí:

| Sloupec | Typ | Popis |
| :--- | :--- | :--- |
| `trade_id` | Text | Identifikátor pokynu klienta (`ORD-000001`) nebo zajištění (`HEDGE-0001`) |
| `timestamp` | ISO Datetime | Časové razítko exekuce obchodu |
| `event_type` | `CLIENT` / `HEDGE` | Typ události: klientský obchod nebo externí tržní hedge |
| `event_subtype` | Text | Podtyp hedge (`OPPORTUNISTIC`, `TIME_STOP`, `WEEKEND_FLATTEN`, `BLOCK_SPLIT`, `HARD_STOP`) |
| `currency_pair` | Text | Měnový pár (`EUR/CZK`, `EUR/USD`, `USD/CZK`) |
| `side` | `BUY` / `SELL` | Směr transakce v základní měně z pohledu protistrany |
| `volume_eur` | Float | Objem transakce v základní měně |
| `execution_rate` | Float | Realizovaný kurz (klientský Ask/Bid nebo externí hedge kurz) |
| `volume_czk` | Float | Objem transakce (nebo CZK ekvivalent u `EUR/USD`) |
| `spread_profit_czk` | Float | Zisk ze spreadu z tohoto obchodu v CZK (u hedge = 0) |
| `balance_eur` | Float | Zůstatek EUR sběrného účtu po provedení obchodu |
| `balance_usd` | Float | Zůstatek USD sběrného účtu po provedení obchodu |
| `balance_czk` | Float | Zůstatek CZK sběrného účtu po provedení obchodu |
| `nop_eur` | Float | Aktuální Net Open Position v EUR po obchodu |
| `market_rate` | Float | Převládající tržní středový kurz v době obchodu |
| `running_pnl_czk` | Float | Průběžné Mark-to-Market PnL v CZK (`balance_czk + balance_eur * market_rate`) |
| `running_pnl_eur` | Float | Průběžné Mark-to-Market PnL v přepočtu na EUR |

---

## Spuštění unit testů

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py"
```
Testy ověřují pricing, klientské toky, automatický hedging, integritu datového loaderu, správnost výpočtu zůstatků a generování CSV.
