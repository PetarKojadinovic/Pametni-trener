"""Storitve, ki dogodke Pametnega trenerja prejemajo prek RabbitMQ (glej rabbit.py).

  analiza     delavec: iz vrste trener.analiza jemlje dogodke trening.dodan, trening analizira
              (analitik.py) in objavi analiza.koncana ali analiza.napaka. Zaženemo jih lahko več:
              posrednik jim sporočila razdeli izmenično (uravnoteženje obremenitve), s prefetch=1
              pa hitrejši delavec prevzame naslednje sporočilo, namesto da bi čakalo na počasnejšega.
  statistika  iz vrste trener.statistika prejema trening.dodan in trening.izbrisan, vodi seštevke
              po uporabnikih in objavi statistika.posodobljena.
  poslusaj    izpisuje vse dogodke na vodilu (začasna vrsta, vezana na '#').
  primer      objavi primer dogodka trening.dodan (preizkus brez brskalnika).

Zagon:
  docker compose up -d
  python rabbit_storitve.py analiza --ime A
  python rabbit_storitve.py analiza --ime B --zakasnitev 3000
  python rabbit_storitve.py statistika
  python rabbit_storitve.py poslusaj
"""

import argparse
import copy
import json
import os
import sys
import threading
import time
import uuid
from collections import defaultdict

import pika

import main as podatki
import rabbit
from analitik import Analitik, NapakaZahtevka

PREMOR_PONOVNE_POVEZAVE = 2.0
PRIMER_TRENINGA = {
    "uporabnik_id": "u01", "datum": "2026-10-08", "trajanje_min": 65, "obcutek": 8,
    "vaje": [
        {"vaja_id": "v01", "serije": [{"ponovitve": 5, "teza": 100}, {"ponovitve": 3, "teza": 110}]},
        {"vaja_id": "v05", "serije": [{"ponovitve": 8, "teza": None}, {"ponovitve": 7, "teza": None}]},
    ],
}


# ---------- obdelava (brez posrednika, zato jo lahko preizkusimo neposredno) ----------

def obdelaj_analizo(analitik, dogodek):
    """trening.dodan -> [(tip, podatki)] za objavo."""
    p = dogodek.get("podatki") or {}
    trening_id = p.get("id")
    trening = copy.deepcopy(p.get("trening") or {})
    trening["shrani"] = False  # delavcev je lahko več, zato nobeden ne spreminja zgodovine
    try:
        r = analitik.analiziraj(trening)
    except NapakaZahtevka as n:
        return [("analiza.napaka", {"trening_id": trening_id, "koda": n.koda, "sporocilo": n.sporocilo,
                                    "polja": n.polja})]
    return [("analiza.koncana", {
        "trening_id": trening_id,
        "uporabnik": r["uporabnik"],
        "datum": r["datum"],
        "povzetek": r["povzetek"],
        "po_vajah": [{k: v.get(k) for k in ("ime", "merilo", "vrednost", "prejsnja", "sprememba_pct", "rekord",
                                            "prvic", "volumen_kg")} for v in r["po_vajah"]],
        "obremenitev": r["obremenitev"],
        "opozorila": r["opozorila"],
        "priporocila": r["priporocila"],
    })]


class Statistika:
    """Seštevki treningov po uporabnikih. Obdelava je idempotentna: RabbitMQ zagotavlja dostavo
    vsaj enkrat, zato ponovno dostavljen dogodek (isti ID treninga) ne spremeni seštevkov."""

    def __init__(self, mapa=podatki.DATA_DIR):
        self.imena = {u.id: f"{u.ime} {u.priimek}" for u in podatki.preberi_uporabnike(mapa / "uporabniki.xml")}
        self.treningi = {}  # id treninga -> povzetek

    def obdelaj(self, dogodek):
        tip, p = dogodek["tip"], dogodek.get("podatki") or {}
        trening_id = p.get("id")
        if tip == "trening.dodan":
            if trening_id in self.treningi:
                return []
            t = p.get("trening") or {}
            serije = [s for v in t.get("vaje") or [] for s in v.get("serije") or []]
            self.treningi[trening_id] = {
                "uporabnik_id": t.get("uporabnik_id"),
                "volumen_kg": sum((s.get("ponovitve") or 0) * (s.get("teza") or 0) for s in serije),
                "serije": len(serije),
                "minute": t.get("trajanje_min") or 0,
                "srpe": (t.get("obcutek") or 0) * (t.get("trajanje_min") or 0),
            }
            uporabnik_id = t.get("uporabnik_id")
        elif tip == "trening.izbrisan":
            odstranjen = self.treningi.pop(trening_id, None)
            if odstranjen is None:
                return []
            uporabnik_id = odstranjen["uporabnik_id"]
        else:
            return []
        return [("statistika.posodobljena", {"trening_id": trening_id, "sprememba": tip,
                                             "uporabnik_id": uporabnik_id, **self.povzetek()})]

    def povzetek(self):
        po = defaultdict(lambda: {"treningov": 0, "volumen_kg": 0.0, "serije": 0, "minute": 0, "srpe": 0})
        for t in self.treningi.values():
            s = po[t["uporabnik_id"]]
            s["treningov"] += 1
            for k in ("volumen_kg", "serije", "minute", "srpe"):
                s[k] += t[k]
        uporabniki = [{"uporabnik_id": uid, "ime": self.imena.get(uid, uid), **s,
                       "volumen_kg": round(s["volumen_kg"], 1)} for uid, s in sorted(po.items())]
        skupaj = {k: round(sum(u[k] for u in uporabniki), 1) for k in ("treningov", "volumen_kg", "serije",
                                                                         "minute", "srpe")}
        return {"po_uporabnikih": uporabniki, "skupaj": skupaj}


# ---------- poraba vrste ----------

def porabljaj(vrsta, obdelaj, ime, prefetch=1, zakasnitev_ms=0, izpis=print, naslov=None,
              tip_napake="analiza.napaka", ustavi=None):
    """Prejema sporočila iz trajne vrste in jih potrjuje (ack) šele po obdelavi in objavi rezultata.

    Če se delavec sesuje pred potrditvijo, posrednik sporočilo vrne v vrsto in ga dobi drug delavec.
    Ob izpadu posrednika se delavec znova poveže (vsaki 2 s). Ustavimo ga z dogodkom `ustavi`
    (threading.Event) ali s Ctrl+C.
    """
    ustavi = ustavi or threading.Event()

    def obdelaj_sporocilo(kanal, metoda, telo):
        zacetek = time.perf_counter()
        try:
            dogodek = rabbit.preberi(telo)
        except ValueError as n:
            izpis(f"[{ime}] zavrženo neveljavno sporočilo: {n}")
            kanal.basic_nack(metoda.delivery_tag, requeue=False)
            return
        if zakasnitev_ms:
            time.sleep(zakasnitev_ms / 1000)  # simulacija počasnejšega delavca
        try:
            izhodi = obdelaj(dogodek)
        except Exception as n:  # napaka v obdelavi ne sme ustaviti delavca
            izhodi = [(tip_napake, {"trening_id": (dogodek.get("podatki") or {}).get("id"),
                                    "koda": "NOTRANJA_NAPAKA", "sporocilo": repr(n), "polja": []})]
        ms = round((time.perf_counter() - zacetek) * 1000, 1)
        for tip, vsebina in izhodi:
            rabbit.objavi(kanal, tip, {**vsebina, "delavec": ime, "obdelava_ms": ms,
                                       "dogodek_id": dogodek["id"]}, vir=ime)
        kanal.basic_ack(metoda.delivery_tag)
        ponovno = " (ponovna dostava)" if metoda.redelivered else ""
        izpis(f"[{ime}] {dogodek['tip']} {dogodek['id']}{ponovno} -> "
              f"{', '.join(t for t, _ in izhodi) or '-'} ({ms} ms)")

    while not ustavi.is_set():
        povezava = None
        try:
            povezava = rabbit.povezi(naslov)
            kanal = povezava.channel()
            rabbit.pripravi_topologijo(kanal)
            kanal.basic_qos(prefetch_count=prefetch)  # največ toliko nepotrjenih sporočil naenkrat
            izpis(f"[{ime}] povezan, poslušam vrsto {vrsta} (prefetch={prefetch}, Ctrl+C za izhod)")
            for metoda, _lastnosti, telo in kanal.consume(vrsta, inactivity_timeout=0.5):
                if ustavi.is_set():
                    break
                if metoda is not None:
                    obdelaj_sporocilo(kanal, metoda, telo)
        except (rabbit.VodiloNiNaVoljo, pika.exceptions.AMQPConnectionError,
                pika.exceptions.ChannelClosedByBroker, pika.exceptions.StreamLostError) as n:
            izpis(f"[{ime}] vodilo ni na voljo ({type(n).__name__}), ponovni poskus čez {PREMOR_PONOVNE_POVEZAVE:.0f} s")
            ustavi.wait(PREMOR_PONOVNE_POVEZAVE)
        finally:
            if povezava is not None and povezava.is_open:
                try:
                    povezava.close()  # nepotrjena sporočila se vrnejo v vrsto
                except pika.exceptions.AMQPError:
                    pass


def poslusaj(kljuc="#", naslov=None):
    povezava = rabbit.povezi(naslov)
    kanal = povezava.channel()
    rabbit.pripravi_topologijo(kanal)
    vrsta = kanal.queue_declare("", exclusive=True, auto_delete=True).method.queue
    kanal.queue_bind(vrsta, rabbit.IZMENJAVA, routing_key=kljuc)

    def ob_sporocilu(_ch, metoda, _l, telo):
        d = rabbit.preberi(telo)
        print(f"{d['cas'][11:23]}  {metoda.routing_key:<24} {d['vir']:<12} "
              f"{json.dumps(d['podatki'], ensure_ascii=False)[:110]}", flush=True)

    kanal.basic_consume(vrsta, ob_sporocilu, auto_ack=True)
    print(f"Poslušam dogodke '{kljuc}' na {rabbit.IZMENJAVA} (vrsta {vrsta}, Ctrl+C za izhod)", flush=True)
    kanal.start_consuming()


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Storitve Pametnega trenerja na RabbitMQ")
    parser.add_argument("--naslov", help=f"naslov AMQP (privzeto {rabbit.NASLOV})")
    sub = parser.add_subparsers(dest="ukaz", required=True)
    a = sub.add_parser("analiza", help="delavec za analizo treningov")
    a.add_argument("--ime", default=f"delavec-{os.getpid()}", help="ime delavca, prikazano na strani")
    a.add_argument("--zakasnitev", type=int, default=0, metavar="MS", help="umetna zakasnitev obdelave (0–10000 ms)")
    a.add_argument("--prefetch", type=int, default=1, help="največ nepotrjenih sporočil hkrati (privzeto 1)")
    sub.add_parser("statistika", help="seštevki treningov po uporabnikih")
    p = sub.add_parser("poslusaj", help="izpis vseh dogodkov")
    p.add_argument("--kljuc", default="#", help="vzorec usmerjevalnega ključa (npr. 'analiza.*')")
    sub.add_parser("primer", help="objavi primer dogodka trening.dodan")
    args = parser.parse_args()

    try:
        if args.ukaz == "analiza":
            analitik = Analitik()
            porabljaj(rabbit.VRSTA_ANALIZA, lambda d: obdelaj_analizo(analitik, d), args.ime,
                      prefetch=max(1, args.prefetch), zakasnitev_ms=max(0, min(args.zakasnitev, 10_000)),
                      naslov=args.naslov)
        elif args.ukaz == "statistika":
            statistika = Statistika()
            porabljaj(rabbit.VRSTA_STATISTIKA, statistika.obdelaj, "statistika", naslov=args.naslov,
                      tip_napake="statistika.napaka")
        elif args.ukaz == "poslusaj":
            poslusaj(args.kljuc, args.naslov)
        else:
            with rabbit.Objavitelj("konzola", args.naslov) as o:
                d = o.objavi("trening.dodan", {"id": uuid.uuid4().hex[:8], "trening": PRIMER_TRENINGA})
            print(f"Objavljeno: trening.dodan {d['id']}")
    except rabbit.VodiloNiNaVoljo as n:
        print(n, file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
