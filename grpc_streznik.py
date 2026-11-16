"""gRPC strežnik Pametnega trenerja (storitev PametniTrener iz proto/trener.proto).

Podatke prebere iz data/uporabniki.xml, data/vaje.xml in data/treningi.xml
(funkcije iz main.py) in jih ponudi prek petih RPC klicev; SpremljajTreninge
je tok s strani strežnika (server-side streaming).

Zagon:  python grpc_streznik.py              (privzeto vrata 50051)
"""

import argparse
import time
from collections import Counter, defaultdict
from concurrent import futures
from datetime import date

import grpc

import main as podatki
import trener_pb2 as pb
import trener_pb2_grpc as pb_grpc

PRIVZETA_VRATA = 50051
PRIVZETI_ZAMIK_MS = 600


def v_vajo(v):
    return pb.Vaja(id=v.id, ime=v.ime, misicna_skupina=v.misicna_skupina, oprema=v.oprema,
                   tezavnost=v.tezavnost, opis=v.opis or "")


def v_uporabnika(u):
    return pb.Uporabnik(id=u.id, ime=u.ime, priimek=u.priimek, email=u.email or "",
                        datum_registracije=u.datum_registracije.isoformat(), cilj=u.cilj, teza=u.teza)


def volumen(t):
    """Serije x ponovitve x teža; vaje z lastno težo nimajo volumna bremena."""
    return t.serije * t.ponovitve * (t.teza_bremena or 0.0)


class PametniTrenerStoritev(pb_grpc.PametniTrenerServicer):
    def __init__(self, mapa=podatki.DATA_DIR):
        self.uporabniki = {u.id: u for u in podatki.preberi_uporabnike(mapa / "uporabniki.xml")}
        self.vaje = {v.id: v for v in podatki.preberi_vaje(mapa / "vaje.xml")}
        # samo treningi z obstoječim uporabnikom in vajo, razvrščeni po datumu
        self.treningi = sorted(
            (t for t in podatki.preberi_treninge(mapa / "treningi.xml")
             if t.uporabnik_id in self.uporabniki and t.vaja_id in self.vaje),
            key=lambda t: (t.datum, t.id),
        )

    # ---------- pomožne ----------

    def _v_trening(self, t):
        u = self.uporabniki[t.uporabnik_id]
        sporocilo = pb.Trening(id=t.id, datum=t.datum.isoformat(), uporabnik_id=u.id,
                               uporabnik=f"{u.ime} {u.priimek}", vaja=v_vajo(self.vaje[t.vaja_id]),
                               serije=t.serije, ponovitve=t.ponovitve, trajanje_min=t.trajanje_min)
        if t.teza_bremena is not None:
            sporocilo.teza_bremena = t.teza_bremena
        return sporocilo

    def _preveri_uporabnika(self, uporabnik_id, context, obvezen=False):
        if not uporabnik_id and not obvezen:
            return
        if uporabnik_id not in self.uporabniki:
            context.abort(grpc.StatusCode.NOT_FOUND, f"Uporabnik '{uporabnik_id}' ne obstaja")

    def _filtriraj(self, uporabnik_id="", skupina="", od="", do=""):
        for t in self.treningi:
            if uporabnik_id and t.uporabnik_id != uporabnik_id:
                continue
            if skupina and self.vaje[t.vaja_id].misicna_skupina.lower() != skupina.lower():
                continue
            if od and t.datum.isoformat() < od:
                continue
            if do and t.datum.isoformat() > do:
                continue
            yield t

    # ---------- RPC klici ----------

    def SeznamUporabnikov(self, request, context):
        return pb.SeznamUporabnikovOdgovor(uporabniki=[v_uporabnika(u) for u in self.uporabniki.values()])

    def SeznamVaj(self, request, context):
        vaje = [v_vajo(v) for v in self.vaje.values()
                if (not request.misicna_skupina or v.misicna_skupina.lower() == request.misicna_skupina.lower())
                and (not request.oprema or v.oprema.lower() == request.oprema.lower())]
        return pb.SeznamVajOdgovor(vaje=vaje)

    def Treningi(self, request, context):
        self._preveri_uporabnika(request.uporabnik_id, context)
        for datum in (request.od, request.do):
            if datum and not _je_datum(datum):
                context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"Neveljaven datum '{datum}' (YYYY-MM-DD)")
        treningi = [self._v_trening(t) for t in
                    self._filtriraj(request.uporabnik_id, request.misicna_skupina, request.od, request.do)]
        return pb.TreningiOdgovor(treningi=treningi, stevilo=len(treningi))

    def Statistika(self, request, context):
        self._preveri_uporabnika(request.uporabnik_id, context, obvezen=True)
        treningi = list(self._filtriraj(request.uporabnik_id))
        po_skupinah = defaultdict(float)
        for t in treningi:
            po_skupinah[self.vaje[t.vaja_id].misicna_skupina] += volumen(t)
        vaje = Counter(self.vaje[t.vaja_id].ime for t in treningi)
        return pb.StatistikaOdgovor(
            uporabnik=v_uporabnika(self.uporabniki[request.uporabnik_id]),
            stevilo_treningov=len(treningi),
            skupaj_minut=sum(t.trajanje_min for t in treningi),
            skupni_volumen_kg=sum(volumen(t) for t in treningi),
            najvecja_teza=max((t.teza_bremena for t in treningi if t.teza_bremena is not None), default=0.0),
            najljubsa_vaja=vaje.most_common(1)[0][0] if vaje else "",
            po_skupinah=[pb.VolumenSkupine(misicna_skupina=s, volumen_kg=v)
                         for s, v in sorted(po_skupinah.items(), key=lambda x: -x[1])],
        )

    def SpremljajTreninge(self, request, context):
        """Tok: treningi po datumu, vsak s sprotnimi seštevki; prekine se, ko odjemalec odide."""
        self._preveri_uporabnika(request.uporabnik_id, context)
        zamik = (request.zamik_ms if request.zamik_ms > 0 else PRIVZETI_ZAMIK_MS) / 1000
        treningi = list(self._filtriraj(request.uporabnik_id))
        sprotni_volumen, sprotne_minute = 0.0, 0
        for i, t in enumerate(treningi, start=1):
            if not context.is_active():
                return
            sprotni_volumen += volumen(t)
            sprotne_minute += t.trajanje_min
            yield pb.NapredekTreninga(trening=self._v_trening(t), zaporedna=i, skupaj=len(treningi),
                                      sprotni_volumen_kg=sprotni_volumen, sprotne_minute=sprotne_minute)
            if i < len(treningi):
                time.sleep(zamik)


def _je_datum(besedilo):
    try:
        date.fromisoformat(besedilo)
        return True
    except ValueError:
        return False


def ustvari_streznik(naslov=f"127.0.0.1:{PRIVZETA_VRATA}", storitev=None):
    """Vrne (strežnik, dejanska vrata); vrata 0 pomenijo prosta vrata (za preizkuse)."""
    streznik = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    pb_grpc.add_PametniTrenerServicer_to_server(storitev or PametniTrenerStoritev(), streznik)
    vrata = streznik.add_insecure_port(naslov)
    return streznik, vrata


def main():
    parser = argparse.ArgumentParser(description="gRPC strežnik Pametnega trenerja")
    parser.add_argument("--vrata", type=int, default=PRIVZETA_VRATA, help=f"vrata (privzeto {PRIVZETA_VRATA})")
    args = parser.parse_args()
    streznik, vrata = ustvari_streznik(f"127.0.0.1:{args.vrata}")
    streznik.start()
    print(f"gRPC strežnik teče na 127.0.0.1:{vrata} (Ctrl+C za izhod)")
    try:
        streznik.wait_for_termination()
    except KeyboardInterrupt:
        streznik.stop(grace=1)


if __name__ == "__main__":
    main()
