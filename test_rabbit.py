"""Preizkusi dogodkovnega vodila.

Obdelava dogodkov (analiza, statistika, ovojnica) se preizkusi brez posrednika.
Integracijski preizkusi zaženejo delavce v nitih in potrebujejo delujoč RabbitMQ
(docker compose up -d); če ni dosegljiv, se preskočijo.
"""

import copy
import json
import threading
import time
import unittest
import uuid

import pika

import rabbit
import rabbit_storitve as st
from analitik import Analitik

TRENING = copy.deepcopy(st.PRIMER_TRENINGA)


def dogodek(tip, podatki):
    return rabbit.ovojnica(tip, podatki, "test")


class TestObdelava(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.analitik = Analitik()

    def test_ovojnica_in_branje(self):
        d = dogodek("trening.dodan", {"id": "t1"})
        self.assertEqual(rabbit.preberi(json.dumps(d).encode()), d)
        self.assertEqual(len(d["id"]), 12)
        with self.assertRaises(ValueError):
            rabbit.preberi(b"[1, 2]")
        with self.assertRaises(ValueError):
            rabbit.preberi(b"ni json")

    def test_analiza_koncana(self):
        [(tip, p)] = st.obdelaj_analizo(self.analitik, dogodek("trening.dodan", {"id": "t1", "trening": TRENING}))
        self.assertEqual(tip, "analiza.koncana")
        self.assertEqual(p["trening_id"], "t1")
        self.assertEqual(p["uporabnik"]["id"], "u01")
        self.assertEqual([v["merilo"] for v in p["po_vajah"]], ["1rm_kg", "ponovitve"])
        self.assertEqual(p["povzetek"]["serije"], 4)

    def test_analiza_ne_spremeni_zgodovine(self):
        prej = len(self.analitik.zgodovina["u01"])
        st.obdelaj_analizo(self.analitik, dogodek("trening.dodan", {"id": "t1", "trening": {**TRENING, "shrani": True}}))
        self.assertEqual(len(self.analitik.zgodovina["u01"]), prej)

    def test_analiza_napaka(self):
        slab = copy.deepcopy(TRENING)
        slab["obcutek"] = 42
        slab["vaje"][0]["serije"][0]["teza"] = None  # počep s palico brez bremena
        [(tip, p)] = st.obdelaj_analizo(self.analitik, dogodek("trening.dodan", {"id": "t2", "trening": slab}))
        self.assertEqual(tip, "analiza.napaka")
        self.assertEqual(p["koda"], "NEVELJAVEN_VNOS")
        self.assertEqual(len(p["polja"]), 2)

    def test_statistika_dodaj_izbrisi_idempotentno(self):
        s = st.Statistika()
        dodan = dogodek("trening.dodan", {"id": "t1", "trening": TRENING})
        [(tip, p)] = s.obdelaj(dodan)
        self.assertEqual(tip, "statistika.posodobljena")
        # volumen: 5*100 + 3*110 = 830, vaje z lastno težo ne prispevajo
        self.assertEqual(p["skupaj"], {"treningov": 1, "volumen_kg": 830, "serije": 4, "minute": 65, "srpe": 520})
        self.assertEqual(p["po_uporabnikih"][0]["ime"], s.imena["u01"])
        self.assertEqual(s.obdelaj(dodan), [])  # ponovna dostava
        s.obdelaj(dogodek("trening.dodan", {"id": "t2", "trening": {**TRENING, "uporabnik_id": "u02"}}))
        [(_, p)] = s.obdelaj(dogodek("trening.izbrisan", {"id": "t1"}))
        self.assertEqual(p["skupaj"]["treningov"], 1)
        self.assertEqual([u["uporabnik_id"] for u in p["po_uporabnikih"]], ["u02"])
        self.assertEqual(s.obdelaj(dogodek("trening.izbrisan", {"id": "t1"})), [])
        self.assertEqual(s.obdelaj(dogodek("analiza.koncana", {})), [])


def vodilo_dosegljivo():
    try:
        rabbit.povezi(cas_povezave=1).close()
        return True
    except rabbit.VodiloNiNaVoljo:
        return False


@unittest.skipUnless(vodilo_dosegljivo(), "RabbitMQ ni dosegljiv (docker compose up -d)")
class TestVodilo(unittest.TestCase):
    """Delavci tečejo v nitih na pravem posredniku; vrsta testa je začasna in vezana na '#'."""

    def setUp(self):
        self.povezava = rabbit.povezi()
        self.kanal = self.povezava.channel()
        rabbit.pripravi_topologijo(self.kanal)
        self.kanal.queue_purge(rabbit.VRSTA_ANALIZA)
        self.kanal.queue_purge(rabbit.VRSTA_STATISTIKA)
        self.vrsta = self.kanal.queue_declare("", exclusive=True).method.queue
        self.kanal.queue_bind(self.vrsta, rabbit.IZMENJAVA, routing_key="#")

        self.ustavi = threading.Event()
        self.niti = []

    def tearDown(self):
        self.ustavi.set()
        for nit in self.niti:
            nit.join(5)
        self.kanal.queue_purge(rabbit.VRSTA_STATISTIKA)  # testni treningi ne smejo ostati v vrsti statistike
        self.povezava.close()

    def zazeni_delavca(self, ime, zakasnitev_ms=0):
        analitik = Analitik()
        nit = threading.Thread(target=st.porabljaj, daemon=True,
                               args=(rabbit.VRSTA_ANALIZA, lambda d: st.obdelaj_analizo(analitik, d), ime),
                               kwargs={"zakasnitev_ms": zakasnitev_ms, "izpis": lambda _: None, "ustavi": self.ustavi})
        nit.start()
        self.niti.append(nit)

    def prejmi(self, tipi, stevilo, cas=15):
        """Prebere sporočila iz testne vrste, dokler ne pride `stevilo` sporočil s tipi iz `tipi`."""
        zbrana, konec = [], time.monotonic() + cas
        for metoda, _l, telo in self.kanal.consume(self.vrsta, auto_ack=True, inactivity_timeout=0.2):
            if metoda is not None:
                d = rabbit.preberi(telo)
                if d["tip"] in tipi:
                    zbrana.append(d)
            if len(zbrana) >= stevilo or time.monotonic() > konec:
                break
        self.kanal.cancel()
        return zbrana

    def test_objava_in_asinhrona_obdelava(self):
        self.zazeni_delavca("test-A")
        time.sleep(0.5)
        tid = uuid.uuid4().hex[:8]
        with rabbit.Objavitelj("test") as o:
            o.objavi("trening.dodan", {"id": tid, "trening": TRENING})
        [rezultat] = self.prejmi({"analiza.koncana"}, 1)
        self.assertEqual(rezultat["podatki"]["trening_id"], tid)
        self.assertEqual(rezultat["podatki"]["delavec"], "test-A")

    def test_uravnotezenje_s_prefetch(self):
        # počasen delavec (1 s na sporočilo) in hiter: s prefetch=1 hitri obdela večino
        self.zazeni_delavca("pocasen", zakasnitev_ms=1000)
        self.zazeni_delavca("hiter")
        time.sleep(0.5)
        with rabbit.Objavitelj("test") as o:
            for _ in range(8):
                o.objavi("trening.dodan", {"id": uuid.uuid4().hex[:8], "trening": TRENING})
        rezultati = self.prejmi({"analiza.koncana"}, 8)
        self.assertEqual(len(rezultati), 8)
        po_delavcih = {}
        for r in rezultati:
            po_delavcih[r["podatki"]["delavec"]] = po_delavcih.get(r["podatki"]["delavec"], 0) + 1
        self.assertGreater(po_delavcih.get("hiter", 0), po_delavcih.get("pocasen", 0))

    def test_sporocilo_caka_v_vrsti_brez_delavca(self):
        # brez naročnika sporočilo ostane v trajni vrsti (asinhrono: objavitelj ne čaka)
        ime = f"test-{uuid.uuid4().hex[:6]}"
        with rabbit.Objavitelj("test") as o:
            o.objavi("trening.dodan", {"id": "caka", "trening": TRENING})
            stanje = o.stanje_vrst()
        if stanje[rabbit.VRSTA_ANALIZA]["narocnikov"] == 0:
            self.assertEqual(stanje[rabbit.VRSTA_ANALIZA]["sporocil"], 1)
        self.zazeni_delavca(ime)
        [rezultat] = self.prejmi({"analiza.koncana"}, 1)
        self.assertEqual(rezultat["podatki"]["trening_id"], "caka")


class TestNiVodila(unittest.TestCase):
    def test_nedosegljiv_posrednik(self):
        with self.assertRaises(rabbit.VodiloNiNaVoljo):
            with rabbit.Objavitelj("test", naslov="amqp://guest:guest@127.0.0.1:1/", cas_povezave=0.5):
                pass


if __name__ == "__main__":
    unittest.main()
