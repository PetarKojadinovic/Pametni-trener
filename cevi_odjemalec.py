"""Odjemalec strežnika Pametnega trenerja prek poimenovane cevi.

Odjemalec obvlada nedosegljiv strežnik:
- če cev še ne obstaja (strežnik ni zagnan), poskuša znova s postopno
  daljšimi premori (0,1 s, 0,2 s, 0,4 s … največ 1 s) do časovne omejitve;
- če so vsi primerki cevi zasedeni, počaka z WaitNamedPipe;
- če strežnik vmes zapre cev (npr. ponovni zagon), se ponovno poveže in
  zahtevek pošlje še enkrat, kadar je to varno (zahtevek še ni bil obdelan
  ali je ukaz idempotenten);
- na odgovor čaka največ `cas_odgovora` sekund, zato nikoli ne obvisi.

Uporablja ga spletna aplikacija (odprti_podatki.py, /api/cevi/...) in konzola:
  python cevi_odjemalec.py pozdrav
  python cevi_odjemalec.py katalog
  python cevi_odjemalec.py profil u01
  python cevi_odjemalec.py analiziraj primer_treninga.json
  python cevi_odjemalec.py primer            (pošlje vgrajen primer treninga)
"""

import argparse
import json
import sys
import threading
import time
import uuid

import pywintypes
import win32file
import win32pipe
import winerror

import cev

IME_CEVI = cev.IME_CEVI  # okoljska spremenljivka PAMETNI_CEV

PRIMER_TRENINGA = {
    "uporabnik_id": "u01",
    "datum": "2026-10-08",
    "trajanje_min": 65,
    "obcutek": 8,
    "shrani": False,
    "vaje": [
        {"vaja_id": "v01", "serije": [{"ponovitve": 5, "teza": 100}, {"ponovitve": 5, "teza": 105},
                                      {"ponovitve": 3, "teza": 110}, {"ponovitve": 3, "teza": 110}]},
        {"vaja_id": "v03", "serije": [{"ponovitve": 6, "teza": 80}, {"ponovitve": 5, "teza": 82.5},
                                      {"ponovitve": 5, "teza": 82.5}]},
        {"vaja_id": "v05", "serije": [{"ponovitve": 8, "teza": None}, {"ponovitve": 7, "teza": None},
                                      {"ponovitve": 6, "teza": None}]},
    ],
}


class StreznikNiNaVoljo(ConnectionError):
    """Strežniški proces ni zagnan ali se ne odziva."""


class NapakaStreznika(Exception):
    """Strežnik je zahtevek prejel, a ga je zavrnil (npr. neveljaven vnos)."""

    def __init__(self, napaka):
        super().__init__(napaka.get("sporocilo", "napaka strežnika"))
        self.koda = napaka.get("koda", "NAPAKA_STREZNIKA")
        self.polja = napaka.get("polja", [])


class OdjemalecCevi:
    def __init__(self, ime=IME_CEVI, cas_povezave=5.0, cas_odgovora=10.0, ob_cakanju=None):
        """ob_cakanju(poskus, premor_s, razlog) se pokliče pred vsakim ponovnim poskusom povezave."""
        self.ime = ime
        self.cas_povezave = cas_povezave
        self.cas_odgovora = cas_odgovora
        self.ob_cakanju = ob_cakanju
        self.rocaj = None
        self.prekrivna = None
        self.ponovnih_povezav = 0
        self._kljucavnica = threading.Lock()

    @property
    def povezan(self):
        return self.rocaj is not None

    def povezi(self, cas=None):
        """Odpre cev; čaka in poskuša znova, dokler strežnik ne postane dosegljiv ali poteče `cas`."""
        if self.rocaj is not None:
            return
        rok = time.monotonic() + (self.cas_povezave if cas is None else cas)
        premor, poskus = 0.1, 0
        while True:
            poskus += 1
            try:
                self.rocaj = cev.odpri(self.ime)
                self.prekrivna = cev.Prekrivna()
                return
            except pywintypes.error as n:
                preostalo = rok - time.monotonic()
                if n.winerror == winerror.ERROR_PIPE_BUSY:
                    razlog = "vsi primerki cevi so zasedeni"
                    if preostalo > 0:
                        try:  # počaka, da strežnik ustvari prost primerek
                            win32pipe.WaitNamedPipe(self.ime, max(1, int(min(preostalo, 1) * 1000)))
                        except pywintypes.error:
                            pass
                        continue
                elif n.winerror == winerror.ERROR_FILE_NOT_FOUND:
                    razlog = "cev ne obstaja (strežnik ni zagnan)"
                else:
                    raise StreznikNiNaVoljo(f"Cevi {self.ime} ni mogoče odpreti: {n.strerror}") from None
                if preostalo <= 0:
                    raise StreznikNiNaVoljo(f"Strežnik ni na voljo: {razlog} (poskusov: {poskus})") from None
                cakanje = min(premor, preostalo)
                if self.ob_cakanju:
                    self.ob_cakanju(poskus, cakanje, razlog)
                time.sleep(cakanje)
                premor = min(premor * 2, 1.0)

    def zapri(self):
        if self.rocaj is not None:
            try:
                win32file.CloseHandle(self.rocaj)
            except pywintypes.error:
                pass
            self.prekrivna.zapri()
        self.rocaj = self.prekrivna = None

    def zahtevaj(self, ukaz, podatki=None, idempotenten=None):
        """Pošlje zahtevek in vrne `rezultat` iz odgovora (ter čas povratne poti v ms)."""
        if idempotenten is None:  # shranjevanje treninga ni varno poslati dvakrat
            idempotenten = not (ukaz == "analiziraj" and (podatki or {}).get("shrani"))
        zahtevek = {"id": uuid.uuid4().hex[:12], "ukaz": ukaz, "podatki": podatki or {}}
        with self._kljucavnica:  # en zahtevek naenkrat na isti povezavi
            for poskus in (1, 2):
                self.povezi()
                zacetek = time.perf_counter()
                poslano = False
                try:
                    cev.pisi(self.rocaj, self.prekrivna, zahtevek)
                    poslano = True
                    odgovor = cev.beri(self.rocaj, self.prekrivna, int(self.cas_odgovora * 1000))
                    break
                except cev.CevPrekinjena:
                    # strežnik je med tem zaprl povezavo (npr. ponovni zagon)
                    self.zapri()
                    self.ponovnih_povezav += 1
                    if poskus == 2 or (poslano and not idempotenten):
                        raise StreznikNiNaVoljo("Strežnik je prekinil povezavo med obdelavo zahtevka") from None
                except cev.CasPotekel:
                    self.zapri()  # stanje povezave ni več znano
                    raise StreznikNiNaVoljo(f"Strežnik ni odgovoril v {self.cas_odgovora:g} s") from None
        cas_ms = round((time.perf_counter() - zacetek) * 1000, 1)
        if odgovor.get("id") != zahtevek["id"]:
            self.zapri()
            raise StreznikNiNaVoljo("Odgovor ne pripada zahtevku")
        if not odgovor.get("ok"):
            raise NapakaStreznika(odgovor.get("napaka") or {})
        return odgovor["rezultat"], {"povratna_pot_ms": cas_ms, "obdelava_ms": odgovor.get("obdelava_ms"),
                                     "id": zahtevek["id"]}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.zapri()


# ---------- konzola ----------

def _izpis_analize(a):
    p, o = a["povzetek"], a["obremenitev"]
    print(f"Analiza treninga {a['datum']} – {a['uporabnik']['ime']} (cilj: {a['uporabnik']['cilj']})")
    print(f"  volumen {p['volumen_kg']:.0f} kg, {p['serije']} serij, {p['ponovitve']} ponovitev, "
          f"{p['trajanje_min']} min, gostota {p['gostota_kg_min']} kg/min, sRPE {p['obremenitev_srpe']}")
    print(f"  skladnost s ciljem {p['skladnost_s_ciljem_pct']} % (razpon {p['razpon_cilja'][0]}–"
          f"{p['razpon_cilja'][1]} pon.)")
    for v in a["po_vajah"]:
        enota = "pon." if v["merilo"] == "ponovitve" else "kg 1RM"
        prej = f"prej {v['prejsnja']} {enota}" if v["prejsnja"] else "prvič"
        rekord = "  ★ REKORD" if v["rekord"] and not v["prvic"] else ""
        print(f"  {v['ime']:20} {v['serije']} serij  {v['vrednost']} {enota} ({prej}){rekord}")
    razmerje = o["razmerje"] if o["razmerje"] is not None else "–"
    print(f"  obremenitev: akutna {o['akutna_min']} min, kronična {o['kronicna_min']} min/teden, "
          f"ACWR {razmerje} ({o['pas']})")
    for s in a["opozorila"]:
        print(f"  ! {s}")
    for s in a["priporocila"]:
        print(f"  > {s}")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Odjemalec Pametnega trenerja prek poimenovane cevi")
    p.add_argument("--cev", default=IME_CEVI, help=f"ime cevi (privzeto {IME_CEVI})")
    p.add_argument("--cakaj", type=float, default=15, help="koliko sekund čakati na strežnik (privzeto 15)")
    ukazi = p.add_subparsers(dest="ukaz", required=True)
    ukazi.add_parser("pozdrav")
    ukazi.add_parser("katalog")
    pr = ukazi.add_parser("profil")
    pr.add_argument("uporabnik")
    an = ukazi.add_parser("analiziraj")
    an.add_argument("datoteka", help="JSON z opisom treninga")
    an.add_argument("--shrani", action="store_true")
    pm = ukazi.add_parser("primer")
    pm.add_argument("--shrani", action="store_true")
    args = p.parse_args()

    def ob_cakanju(poskus, premor, razlog):
        print(f"… {razlog}; poskus {poskus}, znova čez {premor:.1f} s", file=sys.stderr)

    with OdjemalecCevi(args.cev, cas_povezave=args.cakaj, ob_cakanju=ob_cakanju) as o:
        try:
            if args.ukaz in ("analiziraj", "primer"):
                if args.ukaz == "primer":
                    trening = dict(PRIMER_TRENINGA)
                else:
                    with open(args.datoteka, encoding="utf-8") as f:
                        trening = json.load(f)
                trening["shrani"] = args.shrani or trening.get("shrani", False)
                rezultat, meta = o.zahtevaj("analiziraj", trening)
                _izpis_analize(rezultat)
            else:
                podatki = {"uporabnik_id": args.uporabnik} if args.ukaz == "profil" else {}
                rezultat, meta = o.zahtevaj(args.ukaz, podatki)
                print(json.dumps(rezultat, ensure_ascii=False, indent=2))
            print(f"(povratna pot {meta['povratna_pot_ms']} ms, obdelava na strežniku {meta['obdelava_ms']} ms)")
        except StreznikNiNaVoljo as n:
            print(f"Strežnik ni na voljo: {n}", file=sys.stderr)
            sys.exit(2)
        except NapakaStreznika as n:
            print(f"Napaka {n.koda}: {n}", file=sys.stderr)
            for polje in n.polja:
                print(f"  - {polje}", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
