"""gRPC odjemalec Pametnega trenerja.

Uporablja ga spletna aplikacija (odprti_podatki.py, strani /api/grpc/...), ki
odgovore pretvori v JSON za brskalnik; tok SpremljajTreninge posreduje kot
Server-Sent Events. Brskalnik gRPC (HTTP/2 okvirji) ne more klicati neposredno.

Zagon v konzoli (strežnik mora teči):
  python grpc_odjemalec.py uporabniki
  python grpc_odjemalec.py vaje --skupina noge
  python grpc_odjemalec.py treningi --uporabnik u01
  python grpc_odjemalec.py statistika u01
  python grpc_odjemalec.py spremljaj --uporabnik u01 --zamik 300
"""

import argparse
import os

import grpc
from google.protobuf.json_format import MessageToDict

import trener_pb2 as pb
import trener_pb2_grpc as pb_grpc

NASLOV = os.environ.get("PAMETNI_GRPC", "127.0.0.1:50051")
CASOVNA_OMEJITEV = 5  # sekund za preproste klice


class Odjemalec:
    def __init__(self, naslov=NASLOV):
        self.kanal = grpc.insecure_channel(naslov)
        self.stub = pb_grpc.PametniTrenerStub(self.kanal)

    def uporabniki(self):
        return self.stub.SeznamUporabnikov(pb.SeznamUporabnikovZahtevek(), timeout=CASOVNA_OMEJITEV)

    def vaje(self, skupina="", oprema=""):
        return self.stub.SeznamVaj(pb.SeznamVajZahtevek(misicna_skupina=skupina, oprema=oprema),
                                   timeout=CASOVNA_OMEJITEV)

    def treningi(self, uporabnik_id="", skupina="", od="", do=""):
        zahtevek = pb.TreningiZahtevek(uporabnik_id=uporabnik_id, misicna_skupina=skupina, od=od, do=do)
        return self.stub.Treningi(zahtevek, timeout=CASOVNA_OMEJITEV)

    def statistika(self, uporabnik_id):
        return self.stub.Statistika(pb.StatistikaZahtevek(uporabnik_id=uporabnik_id), timeout=CASOVNA_OMEJITEV)

    def spremljaj(self, uporabnik_id="", zamik_ms=0):
        """Vrne iterator sporočil NapredekTreninga (tok); .cancel() ga prekine."""
        return self.stub.SpremljajTreninge(pb.SpremljanjeZahtevek(uporabnik_id=uporabnik_id, zamik_ms=zamik_ms))

    def zapri(self):
        self.kanal.close()


def v_slovar(sporocilo):
    """Sporočilo protobuf -> slovar (imena polj kot v .proto, privzete vrednosti vključene)."""
    return MessageToDict(sporocilo, preserving_proto_field_name=True,
                         always_print_fields_with_no_presence=True)


def main():
    p = argparse.ArgumentParser(description="gRPC odjemalec Pametnega trenerja")
    p.add_argument("--naslov", default=NASLOV, help=f"naslov strežnika (privzeto {NASLOV})")
    ukazi = p.add_subparsers(dest="ukaz", required=True)
    ukazi.add_parser("uporabniki")
    v = ukazi.add_parser("vaje")
    v.add_argument("--skupina", default="")
    v.add_argument("--oprema", default="")
    t = ukazi.add_parser("treningi")
    t.add_argument("--uporabnik", default="")
    t.add_argument("--skupina", default="")
    t.add_argument("--od", default="")
    t.add_argument("--do", default="")
    s = ukazi.add_parser("statistika")
    s.add_argument("uporabnik")
    sp = ukazi.add_parser("spremljaj")
    sp.add_argument("--uporabnik", default="")
    sp.add_argument("--zamik", type=int, default=0, help="ms med sporočili")
    args = p.parse_args()

    o = Odjemalec(args.naslov)
    try:
        if args.ukaz == "uporabniki":
            for u in o.uporabniki().uporabniki:
                print(f"{u.id}  {u.ime} {u.priimek}  cilj: {u.cilj}, {u.teza} kg")
        elif args.ukaz == "vaje":
            for x in o.vaje(args.skupina, args.oprema).vaje:
                print(f"{x.id}  {x.ime}  ({x.misicna_skupina}, {x.oprema}, {x.tezavnost}/5)")
        elif args.ukaz == "treningi":
            odg = o.treningi(args.uporabnik, args.skupina, args.od, args.do)
            for x in odg.treningi:
                teza = f"{x.teza_bremena:.1f} kg" if x.HasField("teza_bremena") else "lastna teža"
                print(f"{x.id}  {x.datum}  {x.uporabnik:20} {x.vaja.ime:22} {x.serije}x{x.ponovitve}  {teza}")
            print(f"Število: {odg.stevilo}")
        elif args.ukaz == "statistika":
            st = o.statistika(args.uporabnik)
            print(f"{st.uporabnik.ime} {st.uporabnik.priimek}: {st.stevilo_treningov} treningov, "
                  f"{st.skupaj_minut} min, volumen {st.skupni_volumen_kg:.0f} kg, "
                  f"največja teža {st.najvecja_teza:.1f} kg, najpogostejša vaja: {st.najljubsa_vaja}")
            for g in st.po_skupinah:
                print(f"  {g.misicna_skupina:10} {g.volumen_kg:8.0f} kg")
        else:
            for n in o.spremljaj(args.uporabnik, args.zamik):
                print(f"[{n.zaporedna}/{n.skupaj}] {n.trening.datum} {n.trening.uporabnik}: {n.trening.vaja.ime}"
                      f"  -> sprotno {n.sprotni_volumen_kg:.0f} kg, {n.sprotne_minute} min")
    except grpc.RpcError as napaka:
        print(f"Napaka gRPC ({napaka.code().name}): {napaka.details()}")
    finally:
        o.zapri()


if __name__ == "__main__":
    main()
