# Manažerské shrnutí: Blunit FX Netter

---

## 1. Strategický koncept a business model

Blunit FX Netter funguje jako **vnitřní směnárna a netting engine** pro klientské směny měnového páru EUR/CZK na sběrném účtu (omnibus account):
* **Generování zisku:** Zisk tvoří vybraný spread z klientských transakcí (výchozí 0,40 % = půl-spread 0,20 % na každé straně).
* **Úspora nákladů:** Přes **92 % klientského objemu** se přirozeně vyrovná uvnitř platformy. Na mezibankovní trh se odesílá pouze nezbytný přebytek, což eliminuje poplatky zprostředkovatelům a snižuje kapitálové nároky.
* **100% zisková historie:** Strategie byla ověřena na 25 letech reálných kurzů ČNB (2000–2024). Všech 25 let skončilo v čistém zisku bez ohledu na kurzové režimy a krize.

---

## 2. Architektura řízení rizik: 4 úrovně ochrany

Pro bezpečný provoz v souladu s institucionálními standardy (Basel III) systém kombinuje čtyři ochranné mechanismy:

| Úroveň ochrany | Mechanismus | Princip fungování |
| :--- | :--- | :--- |
| **1. Objemový limit NOP** | 25 000 EUR limit + 50% buffer | Při překročení limitu se pozice nesmaže celá, ale redukuje na 50 % (12 500 EUR), což ponechává kapacitu pro okamžitý přirozený netting dalších pokynů. |
| **2. Cenové vychylování** | Inventory Skewing (5 bps) | Algoritmický posun klientských kurzů podle stavu účtu: láká protisměrné klienty k rebalancingu bez nutnosti zásahu banky. |
| **3. Tržní časování** | Oportunistický hedging ($k=0{,}75\sigma$) | Při NOP $\ge 17\,500$ EUR systém nečeká na havarijní strop, ale aktivně vyhledá tržní extrém (špičku/propad). **80,5 % všech externích obchodů probíhá v zisku za zvýhodněný kurz.** |
| **4. Časové pojistky (Praxe firem)** | Time-Decay & Weekend Flattening | Ochrana před stárnutím pozice při nízké frekvenci objednávek: automatický časový stop (např. 48 h), víkendové zploštění v pátek v 16:00 UTC a okamžitý split velkých tiketů. |

---

## 3. Shrnutí výsledků: 25 let tržního provozu (2000–2024)

Test proveden na ucelené řadě 41 622 H4 svíček z kurzů ČNB za období 2000 až 2024:

| Metrika | Hodnota za 25 let | Roční průměr | Manažerský komentář |
| :--- | :--- | :--- | :--- |
| **Klientský obrat** | **88,86 mil. EUR** (2 441 mil. CZK) | 3,55 mil. EUR / rok | Stabilní klientský tok napříč čtvrtstoletím. |
| **Zpracované objednávky** | **38 850 pokynů** | 1 554 pokynů / rok | Reprezentativní portfolio firemních konverzí. |
| **Míra internalizace** | **92,94 %** | **92,94 %** | **Pouze 7,06 % objemu** muselo být zajištěno v bance. |
| **Externí zajištění (Hedge)** | 773 transakcí | ~31 obchodů / rok | Z toho **80,5 % oportunistických** (za prémiový kurz). |
| **Havarijní pojistka (Hard Stop)** | 151 transakcí | ~6 obchodů / rok | Náraz na tvrdý limit nastal v průměru jen 6× do roka. |
| **Inkasovaný hrubý spread** | **4 874 770 CZK** | 194 991 CZK / rok | Čistý bezrizikový výnos z klientské marže. |
| **Čistý hospodářský výsledek (MtM)** | **+4 988 016 CZK** (~183 051 EUR) | **+199 521 CZK / rok** | Výsledek po odečtení tržního přecenění a hedgů. |
| **Úspěšnost (Ziskové roky)** | **25 z 25 let (100,0 %)** | 100,0 % | Zisk v každém roce (min. +165 tis., max. +268 tis. CZK). |
| **Denní tržní riziko (VaR 99 %)** | **3 789 CZK** | 3 789 CZK | Tvoří pouhých **1,9 % ročního zisku** (minimální kapitálová náročnost). |

### Odolnost vůči tržním šokům
Systém prokázal robustnost napříč všemi historickými režimy koruny:
1. Dlouhodobé posilování CZK z 36,00 na 24,00 CZK/EUR (2000–2008).
2. Globální finanční krize (2008–2009).
3. Intervenční režim ČNB se zafixovaným kurzem 27,00 CZK/EUR (2013–2017).
4. Pandemické výkyvy (2020) a válečná inflace (2022).

---

## 4. Přechod do praxe: Nízkofrekvenční tok a řízení stárnutí inventáře

V reálném firemním provozu klienti nesměňují kontinuálně každé 4 hodiny, ale nepravidelně (např. jednotky obchodů týdně). Systém je pro tento režim plně uzpůsoben:

1. **Řízení stárnutí pozice (Position Aging & Time-Stop):**
   * Pokud otevřená pozice čeká na protipokyn déle než stanovený limit (např. 24–48 h), systém nenechá běžet tržní drift a pozici jednorázovým časovým hedgem vynuluje na 0 (při částečném rebalancu z jiných spouštěčů se časovač pro zbývající buffer obnoví).
2. **Dynamický Time-Decay:**
   * S přibývajícím časem systém postupně snižuje požadavek na kurzový extrém. Zpočátku trvá na prémiovém kurzu ($k=0{,}75\sigma$), po 36 hodinách bere i průměrný tržní kurz, aby inventář bezpečně uvolnil.
3. **Páteční zploštění (Weekend Flattening):**
   * V pátek v 16:00 UTC před víkendovým uzavřením trhů systém zredukuje pozici na bezpečné minimum (např. 5 000 EUR), čímž zcela eliminuje víkendový gap risk a swapové náklady.
4. **Rozdělení velkých tiketů (Block Order Split):**
   * Pokyny nad 15 000 EUR jsou z 50 % okamžitě zajištěny na mezibankovním trhu (Back-to-Back), čímž se zamezí jednorázovému vyčerpání nettingové kapacity.

---

## 5. Webové rozhraní a ovládání operátora (Dashboard)

Aplikace v [app.py](file:///Users/lieblm/Documents/GitHub/blunit-fx-netter/app.py) poskytuje dispečerovi a risk managerovi kompletní kontrolu:
* **Simulace toku:** Možnost přepnutí mezi vysokofrekvenčním režimem a nízkofrekvenčním firemním provozem (volba průměrné prodlevy v dnech).
* **Dvourozměrný semafor rizika:** Hodnotí nejen absolutní velikost NOP v EUR, ale i dobu držení (kombinace Objem × Čas).
* **Vizuální rozlišení zásahů v grafu:**
  * Žlutá hvězda = Oportunistický hedge (kurzový zisk).
  * Modrý čtverec = Časový hedge (Position Aging Time-Stop).
  * Fialový trojúhelník = Páteční víkendové zploštění.
  * Tyrkysový křížek = Dělení velkého klientského tiketu (Block Split).
  * Červený kosočtverec = Havarijní limit (Hard Stop 25k EUR).
* **Auditní deník transakcí:** Rychlé filtrování podle typu události a jednoklikový export do CSV.
* **Multi-Currency USD režim:** Přepínač pro tří-měnový provoz (`EUR/CZK`, `EUR/USD`, syntetický `USD/CZK`), zobrazení křivky `NOP USD` a porovnání hedgů dle párů (`EUR/USD` vs. `EUR/CZK`).

---

## 6. Rozšíření o USD: Architektura EUR Hub a doporučené parametry

Pro zařazení amerického dolaru využívá engine skutečnost, že `EUR/USD` je nejlikvidnější globální pár (minimální externí spread řádově 0,1–0,3 bps), zatímco `EUR/CZK` a zejména `USD/CZK` jsou tenčí lokální trhy se širším spreadem (3–5 bps).

### Jak systém s USD pracuje
1. **Klientský pohled:** Engine kótuje všechny 3 páry (`EUR/CZK`, `EUR/USD` a syntetický `USD/CZK = EUR/CZK ÷ EUR/USD`).
2. **Křížový netting uvnitř firmy:** Peněženka vede 3 měnové košíky (`EUR`, `USD`, `CZK`). Pokud jeden klient prodá `USD` za `CZK` a druhý koupí `USD` za `EUR`, dolarová expozice se okamžitě vynuluje uvnitř firmy.
3. **Asymetrické zajištění (žádné přímé `USD/CZK` hedgy):** Zbytková `USD` pozice se u brokera **nikdy nehedguje přímo přes `USD/CZK`**, ale výhradně přes likvidní `EUR/USD`. Tím se dolarové riziko levně přelije do `EUR` uzlu (Hubu), kde se následně přirozeně nettuje s hlavním českým `EUR/CZK` tokem.

### Výsledky srovnávacího backtestu (reálná data ČNB, mix 60 % EUR/CZK, 25 % EUR/USD, 15 % USD/CZK)

Předpokládané externí spready brokera: `EUR/USD` 0,2 bps, `EUR/CZK` 3,0 bps, přímý `USD/CZK` 5,0 bps.

| Scénář | Počet pokynů | Hedgy (`EUR/USD` / `EUR/CZK` / `USD/CZK`) | Externí náklad spreadů | Čistý MtM zisk |
| :--- | :---: | :---: | :---: | :---: |
| **2025 – EUR Hub** (přes `EUR/USD`) | 1 542 | **165 / 22 / 0** | **1 684 CZK** | **+167 998 CZK** |
| 2025 – Přímý `USD/CZK` | 1 542 | 0 / 32 / 166 | 9 396 CZK | +166 892 CZK |
| **2025 Řídký tok – EUR Hub** (1 pokyn / 2 dny) | 125 | **43 / 61 / 0** | **1 166 CZK** | **+13 143 CZK** |
| 2025 Řídký tok – Přímý `USD/CZK` | 125 | 0 / 59 / 43 | 2 228 CZK | +10 562 CZK |
| **2020–2025 (6 let) – EUR Hub** | 9 372 | **977 / 156 / 0** | **12 567 CZK** | **+1 043 794 CZK** |
| 2020–2025 (6 let) – Přímý `USD/CZK` | 9 372 | 0 / 182 / 977 | 59 942 CZK | +1 010 526 CZK |

* **Klíčový efekt:** EUR Hub za 6 let (2020–2025) snížil náklady na externí spready brokera o **79 %** (úspora 47 375 CZK), snížil počet `EUR/CZK` hedgů z 182 na 156 a navýšil čistý zisk o **+33 268 CZK**. V řídkém firemním provozu 2025 byl čistý zisk o **+24,4 % vyšší** než při přímém `USD/CZK` zajištění.
* **Poznámka k interpretaci výsledků (Vysokofrekvenční vs. Řídký tok):** Absolutní rozdíl zisku mezi scénářem 2025 (~168 tis. CZK) a scénářem řídkého toku (~13 tis. CZK) je dán výhradně 12× nižším počtem klientských pokynů (1 542 vs. 125 obchodů/rok), nikoliv rozšířením o USD. Při shodném objemu a stejných nulových externích spreadech dosahuje USD Hub srovnatelného nebo mírně vyššího výsledku (+173 388 CZK vs. +172 931 CZK při 48h Time-Stopu).

---

### Výchozí (doporučené) parametry systému a návrhy na úpravy

| Parametr | Výchozí hodnota (`EUR` větev) | Výchozí hodnota (`USD` větev) | Účel a manažerské zdůvodnění |
| :--- | :---: | :---: | :--- |
| **Klientský spread** | 0,40 % (40 bps) | 0,40 % (40 bps) | Primární zdroj výnosu; kryje tržní skluz i řídký tok. |
| **Limit NOP (Hard Stop)** | **25 000 EUR** | **15 000 USD** | `EUR/CZK` má nízkou volatilitu (3,44 % p.a.), unese 25k buffer. `USD` je volatilnější, ale levný na čištění. |
| **Cílový buffer po hedgi** | **50 %** (12 500 EUR) | **0 %** (plné překlopení do EUR) | `EUR/CZK` si nechává polovinu limitu pro další netting; `USD` se výhodně vyčistí celé do EUR. |
| **Inventory Skewing** | **5 bps** | **5 bps** | Láká protisměrné klienty a automaticky balancuje knihu. |
| **Oportunistický práh / $k$** | 17 500 EUR / $k=0{,}75\sigma$ | **5 000 USD / $k=0{,}50\sigma$** | U `USD` stačí mírnější výkyv kurzu pro levné přelití do `EUR`. |
| **Time-Stop (stárnutí pozice)** | 48 hodin (pro řídký tok) | **24 hodin** | Brání vystavení nehedgovaného `USD` makroekonomickým šokům (Fed, CPI, NFP). |
| **Víkendové zploštění** | Pátek 16:00 UTC ($\le 5\,000$ EUR) | Pátek 16:00 UTC ($\le 2\,000$ USD) | Eliminuje víkendový gap risk a trojnásobné swapové náklady. |
| **Split velkých tiketů** | volitelně 15 000 EUR (50 %) | **10 000 USD (50 %)** | Okamžitý Back-to-Back odprodej poloviny velkého `USD` tiketu přes `EUR/USD`. |

#### Návrhy na případné úpravy parametrů podle praxe (ověřeno na datech 2025)

1. **Konzervativní varianta před makrodaty / nízkou likviditou (`10k USD / 3k USD / 12h Time-Stop`):**
   * *Dopad (backtest 2025):* Častější čištění přes `EUR/USD` (266 hedgů vs. 165), identický počet `EUR/CZK` zásahů (22), srovnatelný externí náklad (1 748 CZK) a čistý zisk **+170 800 CZK**.
   * *Kdy použít:* Pokud má firma nevyrovnaný jednosměrný dolarový tok nebo před zasedáními Fedu.
2. **Růstová varianta pro silný obousměrný USD tok (`20k USD / 10k USD / 48h Time-Stop`):**
   * *Dopad (backtest 2025):* Internalizace roste ze 76,8 % na **80,2 %**, počet `EUR/USD` hedgů klesá na 92 a čistý zisk stoupá na **+175 569 CZK** při nákladu 1 811 CZK.
   * *Kdy použít:* Při vyšším počtu firemních `USD` importérů i exportérů, kteří se stíhají potkat do 48 hodin.
3. **Diferenciace klientského spreadu pro `EUR/USD`:**
   * V ostrém provozu lze pro čistý `EUR/USD` nastavit užší klientský spread (např. **0,15–0,25 %** místo 0,40 %) pro vyšší konkurenceschopnost na trhu, zatímco na `EUR/CZK` a `USD/CZK` ponechat standardních **0,40 %**.
4. **Kontrola úrokového diferenciálu (Tom-Next swapy):**
   * U `USD` pozic držených přes noc (Time-Stop > 24 h) průběžně sledovat čistý úrokový diferenciál Fed vs. ECB/ČNB u brokera (Vrstva B) a v případě nepříznivých záporných swapů zkrátit `usd_max_holding_hours` na 12 h nebo 0 % víkendový práh.
