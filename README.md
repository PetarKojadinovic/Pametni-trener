# Pametni trener – obdelava XML dokumentov

Preprosta Python aplikacija, ki prebere tri povezane XML datoteke s podatki o treningih v telovadnici, jih poveže prek ID-jev, filtrira in rezultate izvozi v JSON in XML. Podatkovni model je zasnovan kot osnova za zaledni sistem projekta »Pametni trener«.

## Struktura

```
data/
  uporabniki.xml   12 uporabnikov
  vaje.xml         15 vaj
  treningi.xml     18 treningov
  vaje_splet.json  vaje, pridobljene s spletne strani (nastane ob zagonu scraper.py)
  vaje_splet.xml   isti podatki v XML (nastane ob zagonu scraper.py)
main.py            filtriranje in izvoz XML podatkov
scraper.py         razčlenjevalnik spletne strani z vajami
test_scraper.py    preizkusi razčlenjevalnika (brez omrežja)
requirements.txt   knjižnice za scraper.py in llm_nacrt.py
pxparser.py        razčlenjevalnik datotek PC-Axis (.px)
odprti_podatki.py  spletna aplikacija z odprtimi podatki SURS
test_pxparser.py   preizkusi razčlenjevalnika PX (brez omrežja)
web/index.html     stran z grafi (Chart.js)
llm_nacrt.py       načrt vadbe z LLM (Claude API, strukturiran JSON)
test_llm_nacrt.py  preizkusi prompta in deserializacije (brez omrežja)
web/nacrt.html     obrazec in prikaz načrta vadbe
proto/trener.proto definicija gRPC storitve PametniTrener (proto3)
trener_pb2*.py     koda, generirana iz trener.proto (sporočila in nastavka)
grpc_streznik.py   gRPC strežnik (podatki iz data/*.xml)
grpc_odjemalec.py  gRPC odjemalec (konzola in most za spletno aplikacijo)
test_grpc.py       preizkusi gRPC storitve (strežnik v istem procesu)
web/grpc.html      prikaz treningov prek gRPC, tok v realnem času
cev.py             prenos sporočil JSON po poimenovani cevi (Windows named pipe)
cevi_streznik.py   strežniški proces: analiza treninga, posluša na \\.\pipe\PametniTrener
cevi_odjemalec.py  odjemalec cevi (ponovni poskusi, časovne omejitve) in konzola
test_cevi.py       preizkusi analize in komunikacije po cevi
web/cevi.html      obrazec za trening in prikaz analize, stanje povezave, vrsta čakajočih
analitik.py        analiza treninga (1RM, rekordi, ACWR), skupna za cevi in RabbitMQ
rabbit.py          dogodkovno vodilo: povezava, topologija, objava in branje dogodkov
rabbit_storitve.py storitve na RabbitMQ: delavci analize, statistika, konzolni poslušalec
test_rabbit.py     preizkusi obdelave dogodkov in (ob delujočem RabbitMQ) vodila
web/rabbit.html    objava dogodkov in sprotni prikaz rezultatov (SSE)
docker-compose.yml RabbitMQ z vmesnikom za upravljanje
data/px/           zadnje prenesene datoteke PX (rezerva, če SI-STAT ni dosegljiv)
primer_izhoda/
  filtrirano.json  primer izvoza v JSON
  filtrirano.xml   primer izvoza v XML
```

## Podatki in povezave

| Datoteka | Entiteta | Atributi in polja |
|---|---|---|
| `uporabniki.xml` | `uporabnik` | `id`; ime, priimek, email, datumRegistracije, cilj, teza |
| `vaje.xml` | `vaja` | `id`; ime, misicnaSkupina, oprema, tezavnost, opis |
| `treningi.xml` | `trening` | `id`, `uporabnikId`, `vajaId`; datum, serije, ponovitve, tezaBremena, trajanjeMin |

Povezave: `trening/@uporabnikId` → `uporabnik/@id` in `trening/@vajaId` → `vaja/@id`.

Posebnosti podatkov:
- datumi so v obliki `YYYY-MM-DD`;
- številska polja: serije, ponovitve, teža, trajanje, težavnost;
- manjkajoči podatki: pri nekaterih uporabnikih polje `email` manjka, pri nekaterih vajah je `opis` prazen, pri vajah z lastno težo je `tezaBremena` prazna.

## Zagon

Zahteva Python 3.9 ali novejši, dodatnih knjižnic ni.

```
python main.py
python main.py --skupina noge --od 2026-09-01 --izhod primer_izhoda
python main.py --uporabnik u01
python main.py --min-teza 100
python main.py --oprema palica --do 2026-09-10
```

Filtri (lahko jih kombiniramo):

| Parameter | Pomen |
|---|---|
| `--uporabnik` | ID uporabnika (npr. `u01`) |
| `--skupina` | mišična skupina (npr. `noge`, `prsi`, `hrbet`) |
| `--oprema` | oprema (npr. `palica`, `ročke`, `brez`) |
| `--od`, `--do` | obdobje treningov (`YYYY-MM-DD`) |
| `--min-teza` | najmanjša teža bremena v kg (treningi brez teže se izločijo) |
| `--izhod` | mapa za izvoz (privzeto trenutna) |

## Kaj program naredi

1. Prebere vse tri XML datoteke in jih pretvori v objekte (`dataclass`).
2. Poveže treninge z uporabniki in vajami prek ID-jev (neobstoječe ID-je javi kot opozorilo).
3. Filtrira treninge po izbranih parametrih in jih izpiše v tabeli v konzoli.
4. Shrani rezultat v `filtrirano.json` (seznam objektov) in `filtrirano.xml` (samo filtrirani zapisi).

## Razčlenjevalnik spletne strani (`scraper.py`)

Program prebere imenik vaj na strani [StrengthLog](https://www.strengthlog.com/exercise-directory/), ki je povezana z našim projektom (baza vaj za načrte vadbe). Stran je statična, zato Puppeteer ni potreben; uporabljena sta `requests` (prenos) in `BeautifulSoup` (razčlenjevanje HTML).

Kaj razčleni:
1. **Imenik vaj**: iz razdelka »Muscle Directory« prebere skupine mišic (naslovi `h3`) in povezave do vaj (seznami `li/a`). Angleške skupine preslika v slovenske (`Chest` → `prsi`), enako kot v `vaje.xml`.
2. **Podstran vaje**: opis, primarne in sekundarne mišice ter korake izvedbe. Če podatka na strani ni, ostane prazen (podobno kot pri `opis` v `vaje.xml`).

Zagon (potrebna je enkratna namestitev knjižnic):

```
pip install -r requirements.txt
python scraper.py
python scraper.py --skupina prsi --na-skupino 5
python scraper.py --na-skupino 0 --zakasnitev 2
python scraper.py --brez-podrobnosti
```

| Parameter | Pomen |
|---|---|
| `--na-skupino` | največ vaj na mišično skupino (privzeto 3, `0` = vse) |
| `--skupina` | samo ena skupina (`prsi`, `noge`, `hrbet`, `ramena`, `roke`, `trebuh` …) |
| `--brez-podrobnosti` | samo imenik, brez prenosa podstrani |
| `--zakasnitev` | premor med zahtevki v sekundah (privzeto 1) |
| `--vhod-html` | razčleni shranjeno HTML datoteko imenika namesto prenosa |
| `--izhod` | mapa za izvoz (privzeto `data`) |

Izhod je v `data/vaje_splet.json` (seznam objektov) in `data/vaje_splet.xml`. Vsaka vaja ima unikaten `id` (`w001`, `w002` …), povezavo, skupino, mišice, korake in datum pridobitve (`YYYY-MM-DD`). Ti podatki so namenjeni prikazu vaj v končni aplikaciji.

Spoštovanje strani: program pred prenosom preveri `robots.txt`, med zahtevki počaka in se predstavi s svojim imenom (`User-Agent`). Če se zgradba strani spremeni, program javi jasno napako.

Preizkusi razčlenjevalnika (brez omrežja, na lokalnih HTML odlomkih):

```
python -m unittest -v test_scraper
```

## Odprti podatki Slovenije (`odprti_podatki.py`)

Aplikacija prikazuje statistiko telesne dejavnosti in telesne mase prebivalcev Slovenije, kar je neposredno povezano s projektom (vadba, telesna teža, ITM). Podatki so z [Nacionalnega portala odprtih podatkov](https://podatki.gov.si) oziroma iz podatkovne baze SURS [SI-STAT](https://pxweb.stat.si/SiStatData/pxweb/sl/Data/) in so v obliki **PC-Axis** (`.px`).

| Tabela | Vsebina |
|---|---|
| `0887601S` | pogostost športne ali rekreativne aktivnosti po spolu in starosti |
| `0887602S` | pogostost športne ali rekreativne aktivnosti po statističnih regijah |
| `0889301S` | povprečna telesna višina in teža po spolu in starosti |
| `0889302S` | kategorije indeksa telesne mase (ITM) po spolu in starosti |
| `0889308S` | kategorije ITM po statističnih regijah |

Delovanje:
1. Ob vsakem nalaganju strani (ali ob kliku »Osveži podatke«) zaledje vzporedno prenese vseh pet datotek PX s SI-STAT. Portal ne dovoli neposrednih zahtevkov iz brskalnika (CORS), zato prenos opravi Python strežnik.
2. `pxparser.py` datoteke razčleni brez zunanjih knjižnic: prebere kodno tabelo (`CODEPAGE`), spremenljivke (`STUB`, `HEADING`), vrednosti in kode ter večdimenzionalno matriko `DATA`. Oznake manjkajočih podatkov (`..`, `-`, `z` …) pretvori v prazne vrednosti.
3. Obdelava podatkov:
   - **agregacija:** delež redno aktivnih je seštevek kategorij od »dvakrat na dan« do »1 do 3-krat na teden«; prekomerna masa je seštevek čezmerne hranjenosti in debelosti;
   - **združevanje:** tabeli aktivnosti in ITM se povežeta po imenu statistične regije (kohezijske regije se izločijo);
   - **izpeljava:** iz povprečne višine in teže se izračuna ITM = teža / višina².
4. Stran `web/index.html` z [Chart.js](https://www.chartjs.org/) izriše kazalnike in pet grafov. Filtri (leto, spol, starostna skupina, razvrščanje regij) graf takoj posodobijo.

Če SI-STAT ni dosegljiv, aplikacija uporabi zadnjo uspešno preneseno kopijo iz `data/px/` in to označi na strani.

Zagon (dodatne knjižnice niso potrebne):

```
python odprti_podatki.py
python odprti_podatki.py --vrata 8080
python odprti_podatki.py --izvoz podatki.json
```

Nato odpremo `http://localhost:8000`. Parameter `--izvoz` namesto strežnika samo shrani obdelane podatke v JSON.

Preizkusi:

```
python -m unittest -v test_pxparser
```

## Načrt vadbe z LLM (`llm_nacrt.py`, `web/nacrt.html`)

Aplikacija uporabniku sestavi osebni tedenski načrt vadbe s pomočjo modela Claude (Anthropic, Claude API). Stran je dostopna na `http://localhost:8000/nacrt.html` (povezava je tudi na glavni strani).

**Vhodni podatki** (nič ni statično):
- obrazec: cilj (spustni meni), izkušnje, število treningov na teden, trajanje, oprema in mišične skupine (potrditvena polja), starost, teža, poškodbe/omejitve (besedilo);
- brskalnik: trenutni lokalni čas, dan v tednu in časovni pas (`Intl`), na podlagi katerih model razporedi treninge po datumih (po 18. uri se načrt začne naslednji dan);
- lastni podatki: vaje iz `data/vaje.xml`, filtrirane po izbrani opremi, ki jih model po možnosti uporabi in navede njihov ID.

**Dinamičen prompt:** `sestavi_prompt()` iz teh podatkov sestavi besedilo, npr.:

```
Cilj: povečati največjo moč (nizko število ponovitev, daljši počitki).
Vadi lahko 4-krat na teden, vsakič največ 45 minut ...
Razpoložljiva oprema: brez, drog. Ne predlagaj vaj, ki zahtevajo drugo opremo.
Danes je torek, 2026-11-03, ura 16:38 (Europe/Ljubljana). Načrt se lahko začne danes ...
- v04: Sklece (prsi, oprema: brez, težavnost 2/5)
- v05: Zgibe (hrbet, oprema: drog, težavnost 4/5)
```

**Strukturiran izhod (JSON):** model se kliče z `client.messages.parse(..., output_format=NacrtVadbe)`. API iz razreda ustvari shemo JSON in zagotovi, da odgovor ustreza shemi; SDK ga nato deserializira v objekte:

| Razred (Pydantic, `llm_nacrt.py`) | Polja |
|---|---|
| `NacrtVadbe` | naslov, povzetek, dnevi[], nasveti[], opozorila[] |
| `DanVadbe` | dan, datum, poudarek, trajanje_min, ogrevanje, vaje[], ohlajanje |
| `VajaNacrta` | ime, vaja_id (ID iz `vaje.xml` ali `null`), misicna_skupina, serije, ponovitve, pocitek_s, opomba |

Tudi vhod je razred (`VnosUporabnika`), ki preveri tipe in meje (npr. 1–6 dni, dovoljene vrednosti opreme). Na odjemalcu so v `web/nacrt.html` enaki razredi v JavaScriptu (`NacrtVadbe.izJson()`), iz katerih stran izriše načrt. Pod načrtom sta za preverjanje prikazana poslani prompt in prejeti JSON.

Zagon:

```
pip install -r requirements.txt
set ANTHROPIC_API_KEY=sk-ant-...        (PowerShell: $env:ANTHROPIC_API_KEY="sk-ant-...")
python odprti_podatki.py
python llm_nacrt.py --cilj moč --dni 4 --oprema brez drog     # v konzoli
python llm_nacrt.py --samo-prompt                              # samo prompt, brez klica API
```

Privzeti model je `claude-opus-5-5`; drugega nastavimo z okoljsko spremenljivko `PAMETNI_MODEL` (npr. `claude-haiku-5-5` za cenejše preizkuse).

Preizkusi (brez klica API, z lažnim odjemalcem):

```
python -m unittest -v test_llm_nacrt
```

## Povezava gRPC (`proto/trener.proto`, `grpc_streznik.py`, `web/grpc.html`)

Podatki o uporabnikih, vajah in treningih (`data/*.xml`) se med strežnikom in aplikacijo prenašajo prek **gRPC**. Sporočila so binarno serializirana s **protocol buffers** (proto3).

```
brskalnik (grpc.html) --HTTP/JSON, SSE--> odprti_podatki.py (gRPC odjemalec) --gRPC/HTTP2--> grpc_streznik.py --> data/*.xml
```

Brskalnik ne more neposredno pošiljati okvirjev gRPC (HTTP/2 trailerji), zato je spletno zaledje gRPC odjemalec: odgovor pretvori v JSON (`MessageToDict`), tok pa posreduje kot Server-Sent Events.

**Storitev `PametniTrener`** (1 service, 5 RPC klicev):

| RPC | Tip | Zahtevek → odgovor | Kaj vrne |
|---|---|---|---|
| `SeznamUporabnikov` | preprost | `SeznamUporabnikovZahtevek` → `SeznamUporabnikovOdgovor` | vse uporabnike |
| `SeznamVaj` | preprost | `SeznamVajZahtevek` (skupina, oprema) → `SeznamVajOdgovor` | filtrirane vaje |
| `Treningi` | preprost | `TreningiZahtevek` (uporabnik, skupina, od, do) → `TreningiOdgovor` | treninge z vajo in uporabnikom |
| `Statistika` | preprost | `StatistikaZahtevek` (uporabnik) → `StatistikaOdgovor` | število, minute, volumen, največja teža, volumen po skupinah |
| `SpremljajTreninge` | **pretakanje na strani strežnika** | `SpremljanjeZahtevek` (uporabnik, zamik) → `stream NapredekTreninga` | treninge enega za drugim s sprotnimi seštevki |

Podatkovna sporočila: `Uporabnik`, `Vaja`, `Trening` (vsebuje `Vaja`; `teza_bremena` je `optional`, ker ga vaje z lastno težo nimajo), `VolumenSkupine`, `NapredekTreninga`. Napake se vrnejo s statusi gRPC (`NOT_FOUND` za neznanega uporabnika, `INVALID_ARGUMENT` za neveljaven datum), most jih preslika v HTTP 404/400, nedosegljiv strežnik pa v 503.

**Stran `web/grpc.html`** ob izbiri uporabnika, mišične skupine ali obdobja pokliče ustrezen RPC in tabelo takoj osveži; pri vsakem klicu je izpisan čas odgovora. Gumb »Predvajaj v živo« odpre tok `SpremljajTreninge`: vsak prejeti trening se doda v tabelo, sproti se posodobijo napredek, volumen in trajanje. Tok lahko kadarkoli ustavimo; strežnik takrat preneha pošiljati (`context.is_active()`).

Generiranje kode iz `.proto` (generirane datoteke so že v repozitoriju, ponovno samo ob spremembi):

```
python -m grpc_tools.protoc -Iproto --python_out=. --pyi_out=. --grpc_python_out=. proto/trener.proto
```

Zagon (dva terminala):

```
pip install -r requirements.txt
python grpc_streznik.py                 # gRPC na 127.0.0.1:50051
python odprti_podatki.py                # nato http://localhost:8000/grpc.html
```

Odjemalec v konzoli:

```
python grpc_odjemalec.py uporabniki
python grpc_odjemalec.py vaje --skupina noge
python grpc_odjemalec.py treningi --uporabnik u01 --od 2026-09-01
python grpc_odjemalec.py statistika u01
python grpc_odjemalec.py spremljaj --uporabnik u01 --zamik 300
```

Naslov strežnika spremenimo z okoljsko spremenljivko `PAMETNI_GRPC` (privzeto `127.0.0.1:50051`).

Preizkusi (strežnik se zažene v istem procesu na prostih vratih):

```
python -m unittest -v test_grpc
```

## Poimenovane cevi (`cev.py`, `cevi_streznik.py`, `cevi_odjemalec.py`, `web/cevi.html`)

Aplikacija komunicira s ločenim strežniškim procesom prek **poimenovane cevi** (Windows named pipe) `\\.\pipe\PametniTrener`. Uporabljen je Win32 API (`CreateNamedPipe`, `ConnectNamedPipe`, `CreateFile`, `WaitNamedPipe`, `ReadFile`/`WriteFile`) prek paketa `pywin32`, enako kot ga v .NET ovija `NamedPipeServerStream`/`NamedPipeClientStream`.

```
brskalnik (cevi.html) --HTTP/JSON--> odprti_podatki.py (odjemalec cevi) --\\.\pipe\PametniTrener--> cevi_streznik.py --> data/*.xml
konzola (cevi_odjemalec.py) ---------------------------------------------/
```

**Lastnosti cevi:**
- dvosmerna (`PIPE_ACCESS_DUPLEX`), v načinu sporočil (`PIPE_TYPE_MESSAGE`): en zapis je eno celotno sporočilo JSON (UTF-8), zato meja sporočil ni treba označevati; sporočila, daljša od medpomnilnika (64 KiB), se preberejo v več delih (`ERROR_MORE_DATA`);
- neomejeno primerkov: vsak odjemalec dobi svoj primerek in svojo nit na strežniku, povezava ostane odprta za več zahtevkov;
- prekrivne (overlapped) operacije: branje in čakanje imata časovno omejitev, zato nobena stran ne obvisi;
- `FILE_FLAG_FIRST_PIPE_INSTANCE`: drug proces ne more prevzeti iste cevi (drugi strežnik se zavrne), `PIPE_REJECT_REMOTE_CLIENTS`: samo lokalni odjemalci.

**Protokol** (eno sporočilo v vsako smer):

```
→ {"id": "5d9a44adf9d6", "ukaz": "analiziraj", "podatki": {...}}
← {"id": "5d9a44adf9d6", "ok": true, "rezultat": {...}, "obdelava_ms": 3.1}
← {"id": "...", "ok": false, "napaka": {"koda": "NEVELJAVEN_VNOS", "sporocilo": "...", "polja": ["vaje[0].serije[1].teza: ..."]}}
```

| Ukaz | Podatki | Rezultat |
|---|---|---|
| `pozdrav` | – | PID, čas zagona, aktivni odjemalci, obdelani zahtevki |
| `katalog` | – | uporabniki (s ciljem in razponom ponovitev) in vaje |
| `profil` | `uporabnik_id` | dni vadbe, minute, osebni rekordi po vajah |
| `analiziraj` | trening (spodaj) | analiza treninga; ob `shrani: true` se trening doda v dnevnik strežnika |

**Podatki** se nanašajo na domeno projekta. Odjemalec pošlje opravljen trening z vsemi serijami:

```json
{"uporabnik_id": "u01", "datum": "2026-10-08", "trajanje_min": 65, "obcutek": 8, "shrani": false,
 "vaje": [{"vaja_id": "v01", "serije": [{"ponovitve": 5, "teza": 100}, {"ponovitve": 3, "teza": 110}]},
          {"vaja_id": "v05", "serije": [{"ponovitve": 8, "teza": null}]}]}
```

Strežnik ga primerja z zgodovino uporabnika (`data/treningi.xml` in prej shranjeni treningi) in vrne:
- po vajah: volumen, ocena največje moči 1RM (Epley: teža × (1 + ponovitve/30)), prejšnji rekord, spremembo v %, povprečno intenzivnost (% 1RM) in oznako osebnega rekorda; pri vajah z lastno težo (`brez`, `drog`) se primerja največ ponovitev v seriji;
- serije in volumen po mišičnih skupinah;
- skladnost s ciljem uporabnika (delež serij v razponu ponovitev: moč 1–6, mišična masa 6–12, kondicija 8–15, hujšanje 10–20);
- obremenitev sRPE (občutek napora × minute) in razmerje akutne in kronične obremenitve ACWR (minute zadnjih 7 dni proti tedenskemu povprečju 28 dni; pasovi nizka / optimalna 0,8–1,3 / povišana / tveganje > 1,5);
- opozorila (npr. nenavadno velik skok 1RM, preveč serij za eno skupino, tveganje poškodbe) in priporočila.

Strežnik preveri vse vhodne podatke naenkrat in vrne seznam vseh napačnih polj (npr. vaja s palico brez bremena, RPE izven 1–10, neznana vaja).

**Ko strežnik ni na voljo:**
- odjemalec (`OdjemalecCevi`) ob manjkajoči cevi poskuša znova s postopno daljšimi premori (0,1 s → 1 s) do časovne omejitve, ob zasedeni cevi počaka z `WaitNamedPipe`; konzolni odjemalec lahko zaženemo pred strežnikom in počaka nanj (`--cakaj`, privzeto 15 s);
- če strežnik vmes zapre povezavo (ponovni zagon), se odjemalec poveže znova in zahtevek ponovi, kadar je to varno (shranjevanje treninga se ne ponovi, da ne nastane dvojnik); na odgovor čaka največ 10 s;
- spletno zaledje čaka na cev največ 1,5 s in nato vrne 503, zato stran nikoli ne obvisi;
- stran `web/cevi.html` prikazuje stanje povezave (lučka, PID, število odjemalcev) in jo samodejno preverja (ob izpadu z odštevanjem in daljšimi premori 2 → 16 s). Obrazec ostane uporaben: trening, oddan med izpadom, gre v **vrsto čakajočih** in se pošlje samodejno, ko se strežnik vrne. Ob prvi povezavi se naložita katalog in profil.

Pod analizo sta prikazani sporočili JSON, ki sta šli po cevi, v dnevniku komunikacije pa vsak zahtevek s časom povratne poti po cevi in časom obdelave na strežniku.

Zagon (Windows; dva terminala, vrstni red ni pomemben):

```
pip install -r requirements.txt
python cevi_streznik.py                     # posluša na \\.\pipe\PametniTrener
python cevi_streznik.py --zakasnitev 800    # počasnejša obdelava za prikaz odzivnosti strani
python odprti_podatki.py                    # nato http://localhost:8000/cevi.html
```

Odjemalec v konzoli:

```
python cevi_odjemalec.py pozdrav
python cevi_odjemalec.py katalog
python cevi_odjemalec.py profil u01
python cevi_odjemalec.py primer --shrani            # vgrajen primer treninga
python cevi_odjemalec.py analiziraj trening.json
```

Ime cevi spremenimo z okoljsko spremenljivko `PAMETNI_CEV` ali parametrom `--cev`.

Preizkusi (strežnik teče v niti istega procesa na cevi z unikatnim imenom; preverjajo tudi nedosegljiv strežnik, kasnejši zagon, ponovni zagon, časovno omejitev, hkratne odjemalce in sporočila nad 64 KiB):

```
python -m unittest -v test_cevi
```

## Dogodkovno vodilo RabbitMQ (`rabbit.py`, `rabbit_storitve.py`, `web/rabbit.html`)

Komponente aplikacije si dogodke izmenjujejo asinhrono prek **RabbitMQ** (protokol AMQP 0-9-1, Python paket `pika`). Objavitelj dogodek pošlje na izmenjavo in ne čaka na obdelavo; ne ve, kdo bo dogodek prejel. Naročniki dogodke prejemajo iz svojih vrst in ne vedo, od kod so prišli.

```
brskalnik --POST /api/rabbit/dogodek--> odprti_podatki.py --trening.dodan / trening.izbrisan--> ┐
                                                                                                │
                                         izmenjava trener.dogodki (topic, trajna)  <────────────┘
                                          │ trening.dodan        │ trening.*             │ #
                                          ▼                      ▼                       ▼
                                   vrsta trener.analiza   vrsta trener.statistika   začasna vrsta za vsak odprt zavihek
                                          │ (prefetch=1)         │                       │
                              delavci analize A, B, …    storitev statistika      odprti_podatki.py --SSE--> brskalnik
                                          │                      │
                                          └─ analiza.koncana / analiza.napaka, statistika.posodobljena ─> izmenjava
```

**Pojmi in topologija:**

| Pojem | V projektu |
|---|---|
| povezava (connection) | `rabbit.povezi()`, naslov iz `PAMETNI_RABBIT` (privzeto `amqp://guest:guest@localhost:5672/`) |
| kanal (channel) | en kanal na povezavo; objavitelj ima vklopljene potrditve objave (`confirm_delivery`) |
| izmenjava (exchange) | `trener.dogodki`, tip **topic**: usmerja po vzorcu ključa (`trening.*`, `#`) |
| vrsta (queue) | `trener.analiza` (ključ `trening.dodan`), `trener.statistika` (ključ `trening.*`), obe trajni; vsak zavihek brskalnika in konzolni poslušalec dobita začasno vrsto (`exclusive`, `auto_delete`), vezano na `#` |

Uporabljena sta oba načina komunikacije:
- **delovna vrsta (work queue)**: več delavcev analize bere isto vrsto `trener.analiza`. Posrednik jim sporočila deli izmenično (uravnoteženje obremenitve). Ker ima vsak `prefetch=1`, dobi delavec naslednje sporočilo šele, ko potrdi prejšnje. Hitrejši delavec zato obdela več sporočil in sporočila ne čakajo na počasnejšega;
- **objava/naročnina (publish/subscribe)**: isti dogodek `trening.dodan` dobijo delavci analize, storitev statistike in vsi odprti zavihki, vsak v svoji vrsti.

**Dogodki** (ovojnica JSON; tip je hkrati usmerjevalni ključ):

```json
{"id": "586c5a7479ac", "tip": "trening.dodan", "cas": "2026-12-07T17:35:06.719", "vir": "splet",
 "podatki": {"id": "n1yp3ouy", "trening": {"uporabnik_id": "u01", "datum": "2026-12-07", "trajanje_min": 60,
             "obcutek": 7, "vaje": [{"vaja_id": "v01", "serije": [{"ponovitve": 5, "teza": 100}]}]}}}
```

| Tip | Objavi | Prejme | Vsebina |
|---|---|---|---|
| `trening.dodan` | stran (gumb »Objavi trening«) | analiza, statistika, zavihki | trening s serijami (oblika kot pri cevi) |
| `trening.izbrisan` | stran (gumb »Izbriši«) | statistika, zavihki | ID treninga |
| `analiza.koncana` | delavec analize | zavihki | 1RM in rekordi po vajah, volumen, skladnost s ciljem, ACWR, priporočila, ime delavca, čas obdelave |
| `analiza.napaka` | delavec analize | zavihki | koda in seznam napačnih polj (npr. RPE izven 1–10) |
| `statistika.posodobljena` | storitev statistike | zavihki | seštevki po uporabnikih in skupaj |

Analiza uporablja isti modul kot strežnik cevi (`analitik.py`). Delavcev je lahko več, zato analiza ne spreminja zgodovine (`shrani=false`).

**Zanesljivost:**
- izmenjava, vrste in sporočila so trajni (`durable`, `delivery_mode=2`) in preživijo ponovni zagon posrednika;
- objava z **publisher confirms**: zaledje vrne 202 šele, ko posrednik sprejme sporočilo. Če RabbitMQ ni dosegljiv, vrne 503;
- delavec sporočilo potrdi (`basic_ack`) šele po obdelavi in objavi rezultata. Če se delavec ustavi med obdelavo, posrednik sporočilo vrne v vrsto in ga dobi drug delavec. Neveljavno sporočilo se zavrže (`basic_nack`, brez vračanja v vrsto);
- dostava je *vsaj enkrat*, zato je statistika idempotentna: ponovno dostavljen dogodek z istim ID-jem treninga ne spremeni seštevkov;
- če delavca ni, dogodki počakajo v vrsti in se obdelajo, ko se delavec zažene. Delavci in stran se ob izpadu posrednika sami znova povežejo (delavec vsaki 2 s, `EventSource` vsake 3 s).

**Stran `web/rabbit.html`:** obrazec za trening (uporabnik, datum, trajanje, RPE, poljubno vaj) in gumb »Objavi 6 naključnih«, ki pokaže porazdelitev med delavce. Stran prek Server-Sent Events (`/api/rabbit/tok`) prejema vsa sporočila z vodila in brez osveževanja sproti:
- doda vrstico treninga, ko pride `trening.dodan`;
- ob `analiza.koncana` izpolni analizo (kateri delavec, čas obdelave, volumen, skladnost, rekordi);
- ob `trening.izbrisan` odstrani vrstico;
- ob `statistika.posodobljena` posodobi seštevke.

Prikazuje tudi stanje vrst (čakajoča sporočila, število naročnikov), števec obdelanih sporočil po delavcih in dnevnik vseh sporočil. Seznam treningov se gradi samo iz dogodkov. Če stran odpremo v dveh zavihkih, se trening, dodan v enem, takoj prikaže v obeh.

Zagon (Docker; vsak ukaz v svojem terminalu):

```
docker compose up -d                                       # RabbitMQ, upravljanje na http://localhost:15672 (guest/guest)
pip install -r requirements.txt
python rabbit_storitve.py analiza --ime A
python rabbit_storitve.py analiza --ime B --zakasnitev 1500  # počasnejši delavec
python rabbit_storitve.py statistika
python odprti_podatki.py                                     # nato http://localhost:8000/rabbit.html
```

Brez Dockerja lahko namestimo RabbitMQ za Windows (https://www.rabbitmq.com/docs/install-windows) z enakimi privzetimi nastavitvami.

Konzola:

```
python rabbit_storitve.py poslusaj                   # izpis vseh dogodkov na vodilu
python rabbit_storitve.py poslusaj --kljuc "analiza.*"
python rabbit_storitve.py primer                     # objavi primer treninga brez brskalnika
```

Preizkusi: obdelava dogodkov in idempotentnost statistike se preverijo brez posrednika. Ob delujočem RabbitMQ se preverijo še asinhrona obdelava, uravnoteženje med počasnim in hitrim delavcem s `prefetch=1` in čakanje sporočila v vrsti brez delavca. Delavci pri tem tečejo v nitih.

```
python -m unittest -v test_rabbit
```
