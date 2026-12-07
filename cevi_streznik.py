"""Strežniški proces Pametnega trenerja, dosegljiv prek poimenovane cevi \\\\.\\pipe\\PametniTrener.

Odjemalec (cevi_odjemalec.py ali spletna aplikacija) pošlje opravljen trening
s serijami, strežnik pa ga primerja z zgodovino uporabnika iz data/*.xml in
vrne analizo: ocena največje moči (1RM), osebni rekordi, volumen po mišičnih
skupinah, skladnost s ciljem uporabnika in razmerje akutne in kronične
obremenitve (ACWR). Shranjeni treningi ostanejo v pomnilniku strežnika in
vplivajo na naslednje analize.

Protokol (eno sporočilo JSON v vsako smer):
  zahtevek  {"id": "...", "ukaz": "pozdrav|katalog|profil|analiziraj", "podatki": {...}}
  odgovor   {"id": "...", "ok": true,  "rezultat": {...}, "obdelava_ms": 3}
            {"id": "...", "ok": false, "napaka": {"koda": "...", "sporocilo": "...", "polja": [...]}}

Zagon:  python cevi_streznik.py [--zakasnitev 800]
"""

import argparse
import os
import sys
import threading
import time
from datetime import datetime

import pywintypes
import win32pipe
import winerror

import cev
from analitik import (  # noqa: F401  (ponovno izvoženo za obstoječe uvoze)
    OPREMA_Z_LASTNO_TEZO, PASOVI_ACWR, RAZPON_CILJA, Analitik, NapakaZahtevka, ocena_1rm, pas_acwr,
)

RAZLICICA = "1.0"


# ---------- strežnik ----------

class Streznik:
    def __init__(self, ime_cevi=cev.IME_CEVI, analitik=None, zakasnitev_ms=0, izpis=print):
        self.ime_cevi = ime_cevi
        self.analitik = analitik or Analitik()
        self.zakasnitev = zakasnitev_ms / 1000
        self._izpis = izpis
        self.ustavljen = threading.Event()
        self.napaka = None  # npr. cev že uporablja drug proces
        self.zagon = datetime.now()
        self.odjemalcev = 0
        self.zahtevkov = 0
        self._stevec = threading.Lock()
        self.ukazi = {"pozdrav": self.pozdrav, "katalog": self.analitik.katalog,
                      "profil": self.analitik.profil, "analiziraj": self.analitik.analiziraj}

    def izpis(self, besedilo):
        """Dnevnik v konzoli; napaka pri izpisu (npr. zaprt stdout) ne sme prekiniti odjemalca."""
        try:
            self._izpis(besedilo)
        except (OSError, ValueError):
            pass

    def pozdrav(self, _):
        return {"streznik": "PametniTrener", "razlicica": RAZLICICA, "pid": os.getpid(), "cev": self.ime_cevi,
                "zagnan": self.zagon.isoformat(timespec="seconds"), "aktivnih_odjemalcev": self.odjemalcev,
                "obdelanih_zahtevkov": self.zahtevkov, "shranjenih_treningov": self.analitik.shranjeni}

    def obdelaj(self, zahtevek):
        """Zahtevek (slovar) -> odgovor (slovar); napake se vrnejo kot del odgovora."""
        zacetek = time.perf_counter()
        id_ = zahtevek.get("id") if isinstance(zahtevek, dict) else None
        try:
            if not isinstance(zahtevek, dict) or zahtevek.get("ukaz") not in self.ukazi:
                raise NapakaZahtevka("NEZNAN_UKAZ", f"Neznan ukaz; podprti: {', '.join(self.ukazi)}")
            if self.zakasnitev:
                time.sleep(self.zakasnitev)  # simulacija počasnejše obdelave
            rezultat = self.ukazi[zahtevek["ukaz"]](zahtevek.get("podatki") or {})
            odgovor = {"id": id_, "ok": True, "rezultat": rezultat}
        except NapakaZahtevka as n:
            odgovor = {"id": id_, "ok": False, "napaka": {"koda": n.koda, "sporocilo": n.sporocilo, "polja": n.polja}}
        except Exception as n:  # napaka v strežniku ne sme podreti povezave
            odgovor = {"id": id_, "ok": False, "napaka": {"koda": "NAPAKA_STREZNIKA", "sporocilo": str(n), "polja": []}}
        with self._stevec:
            self.zahtevkov += 1
        odgovor["obdelava_ms"] = round((time.perf_counter() - zacetek) * 1000, 1)
        return odgovor

    def _odjemalec(self, rocaj, st):
        """Nit za enega odjemalca: bere zahtevke, dokler odjemalec ne zapre cevi."""
        prekrivna = cev.Prekrivna()
        with self._stevec:
            self.odjemalcev += 1
        self.izpis(f"[odjemalec {st}] povezan")
        try:
            while not self.ustavljen.is_set():
                try:
                    zahtevek = cev.beri(rocaj, prekrivna, ustavi=self.ustavljen.is_set)
                except ValueError as n:  # neveljaven JSON ali preveliko sporočilo
                    cev.pisi(rocaj, prekrivna, {"id": None, "ok": False,
                                                 "napaka": {"koda": "NEVELJAVNO_SPOROCILO", "sporocilo": str(n),
                                                            "polja": []}})
                    continue
                odgovor = self.obdelaj(zahtevek)
                self.izpis(f"[odjemalec {st}] {zahtevek.get('ukaz')} -> "
                           f"{'ok' if odgovor['ok'] else odgovor['napaka']['koda']} ({odgovor['obdelava_ms']} ms)")
                cev.pisi(rocaj, prekrivna, odgovor)
        except (cev.CevPrekinjena, cev.CasPotekel):
            pass
        finally:
            with self._stevec:
                self.odjemalcev -= 1
            self.izpis(f"[odjemalec {st}] odklopljen")
            try:
                win32pipe.DisconnectNamedPipe(rocaj)
            except pywintypes.error:
                pass
            rocaj.Close()
            prekrivna.zapri()

    def teci(self, pripravljen=None):
        """Glavna zanka: ustvari primerek cevi, počaka odjemalca in ga preda novi niti."""
        prekrivna = cev.Prekrivna()
        st = 0
        try:
            rocaj = cev.ustvari_primerek(self.ime_cevi, prvi=True)
        except pywintypes.error as n:
            self.napaka = (f"Cevi {self.ime_cevi} ni mogoče ustvariti: {n.strerror} "
                           f"(ali že teče drug strežnik?)")
            prekrivna.zapri()
            if pripravljen:
                pripravljen.set()
            return
        if pripravljen:
            pripravljen.set()
        try:
            while not self.ustavljen.is_set():
                if rocaj is None:
                    rocaj = cev.ustvari_primerek(self.ime_cevi)
                try:
                    if win32pipe.ConnectNamedPipe(rocaj, prekrivna.ovl) == winerror.ERROR_IO_PENDING:
                        prekrivna.pocakaj(rocaj, None, ustavi=self.ustavljen.is_set)
                except cev.CasPotekel:  # strežnik se ustavlja (primerek zapre finally)
                    break
                except pywintypes.error as n:
                    if n.winerror != winerror.ERROR_PIPE_CONNECTED:  # odjemalec je bil hitrejši – v redu
                        rocaj.Close()
                        rocaj = None
                        continue
                st += 1
                threading.Thread(target=self._odjemalec, args=(rocaj, st), daemon=True).start()
                rocaj = None
        finally:
            if rocaj is not None:
                rocaj.Close()
            prekrivna.zapri()

    def ustavi(self):
        self.ustavljen.set()


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Strežnik Pametnega trenerja prek poimenovane cevi")
    p.add_argument("--cev", default=cev.IME_CEVI, help=f"ime cevi (privzeto {cev.IME_CEVI})")
    p.add_argument("--zakasnitev", type=int, default=0, metavar="MS",
                   help="umetna zakasnitev obdelave vsakega zahtevka (za prikaz odzivnosti aplikacije)")
    args = p.parse_args()
    streznik = Streznik(args.cev, zakasnitev_ms=args.zakasnitev, izpis=lambda s: print(s, flush=True))
    pripravljen = threading.Event()
    nit = threading.Thread(target=streznik.teci, args=(pripravljen,), daemon=True)
    nit.start()
    pripravljen.wait()
    if not streznik.napaka:
        print(f"Strežnik posluša na cevi {args.cev} (PID {os.getpid()}, Ctrl+C za izhod)", flush=True)
    try:
        while nit.is_alive():
            nit.join(0.5)
    except KeyboardInterrupt:
        print("Ustavljam strežnik …")
        streznik.ustavi()
        nit.join(2)
    if streznik.napaka:
        print(streznik.napaka, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
