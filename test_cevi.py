"""Preizkusi poimenovanih cevi: strežnik teče v niti istega procesa na cevi z unikatnim imenom."""

import copy
import threading
import time
import unittest
import uuid

import cevi_odjemalec as odj
import cevi_streznik as srv


def nova_cev():
    return rf"\\.\pipe\PametniTrener-test-{uuid.uuid4().hex[:8]}"


def zazeni(ime, zakasnitev_ms=0):
    streznik = srv.Streznik(ime, zakasnitev_ms=zakasnitev_ms, izpis=lambda _: None)
    pripravljen = threading.Event()
    threading.Thread(target=streznik.teci, args=(pripravljen,), daemon=True).start()
    pripravljen.wait(2)
    return streznik


class TestAnaliza(unittest.TestCase):
    """Domenska logika brez cevi."""

    @classmethod
    def setUpClass(cls):
        cls.a = srv.Analitik()

    def test_ocena_1rm(self):
        self.assertEqual(srv.ocena_1rm(100, 1), 100)
        self.assertEqual(srv.ocena_1rm(100, 8), 126.7)
        self.assertIsNone(srv.ocena_1rm(None, 8))

    def test_primer_rekordi_in_lastna_teza(self):
        r = self.a.analiziraj(copy.deepcopy(odj.PRIMER_TRENINGA))
        pocep, potisk, zgibe = r["po_vajah"]
        # zgodovina u01: počep 4x8 @100 -> 1RM 126,7; 3x110 -> 121 ni rekord
        self.assertEqual(pocep["prejsnja"], 126.7)
        self.assertFalse(pocep["rekord"])
        # zgibe so vaja z lastno težo: primerja se največ ponovitev (prej 7)
        self.assertEqual((zgibe["merilo"], zgibe["vrednost"], zgibe["prejsnja"]), ("ponovitve", 8, 7))
        self.assertTrue(zgibe["rekord"])
        self.assertEqual(zgibe["volumen_kg"], 0)
        self.assertEqual(r["povzetek"]["serije"], 10)
        self.assertEqual(r["povzetek"]["volumen_kg"], pocep["volumen_kg"] + potisk["volumen_kg"])
        self.assertIsNone(r["shranjen_id"])

    def test_skladnost_s_ciljem(self):
        r = self.a.analiziraj(copy.deepcopy(odj.PRIMER_TRENINGA))
        # cilj u01 = moč (1-6 pon.): izven razpona so samo zgibe 8 in 7
        self.assertEqual(r["povzetek"]["skladnost_s_ciljem_pct"], 80)

    def test_shranjevanje_vpliva_na_obremenitev(self):
        a = srv.Analitik()
        t = copy.deepcopy(odj.PRIMER_TRENINGA)
        t["datum"] = "2026-11-20"  # zadnji trening u01 je 2026-10-05, izven 28 dni
        self.assertEqual(a.analiziraj(t)["obremenitev"]["pas"], "premalo zgodovine")
        for datum in ("2026-11-06", "2026-11-13"):
            a.analiziraj({**t, "datum": datum, "shrani": True})
        o = a.analiziraj(t)["obremenitev"]
        self.assertIsNotNone(o["razmerje"])
        self.assertEqual(o["akutna_min"], 65)
        self.assertEqual(a.shranjeni, 2)

    def test_validacija_zbere_vse_napake(self):
        t = copy.deepcopy(odj.PRIMER_TRENINGA)
        t["obcutek"] = 11
        t["vaje"][0]["serije"][0]["teza"] = None  # počep brez bremena
        t["vaje"].append({"vaja_id": "v99", "serije": [{"ponovitve": 5}]})
        with self.assertRaises(srv.NapakaZahtevka) as ctx:
            self.a.analiziraj(t)
        polja = " ".join(ctx.exception.polja)
        self.assertEqual(len(ctx.exception.polja), 3)
        self.assertIn("obcutek", polja)
        self.assertIn("vaje[0].serije[0].teza", polja)
        self.assertIn("v99", polja)


class TestCev(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ime = nova_cev()
        cls.streznik = zazeni(cls.ime)

    @classmethod
    def tearDownClass(cls):
        cls.streznik.ustavi()

    def test_pozdrav_in_katalog(self):
        with odj.OdjemalecCevi(self.ime) as o:
            pozdrav, meta = o.zahtevaj("pozdrav")
            self.assertEqual(pozdrav["cev"], self.ime)
            katalog, _ = o.zahtevaj("katalog")  # ista povezava za več zahtevkov
            self.assertEqual(len(katalog["uporabniki"]), 12)
            self.assertEqual(len(katalog["vaje"]), 15)
            self.assertGreater(meta["povratna_pot_ms"], 0)

    def test_analiza_prek_cevi(self):
        with odj.OdjemalecCevi(self.ime) as o:
            r, _ = o.zahtevaj("analiziraj", copy.deepcopy(odj.PRIMER_TRENINGA))
        self.assertEqual(len(r["po_vajah"]), 3)
        self.assertEqual(r["uporabnik"]["id"], "u01")

    def test_napake_strezika(self):
        with odj.OdjemalecCevi(self.ime) as o:
            with self.assertRaises(odj.NapakaStreznika) as ctx:
                o.zahtevaj("profil", {"uporabnik_id": "u99"})
            self.assertEqual(ctx.exception.koda, "NI_NAJDENO")
            with self.assertRaises(odj.NapakaStreznika) as ctx:
                o.zahtevaj("brisi_vse")
            self.assertEqual(ctx.exception.koda, "NEZNAN_UKAZ")
            pozdrav, _ = o.zahtevaj("pozdrav")  # povezava po napaki še vedno deluje
            self.assertGreaterEqual(pozdrav["obdelanih_zahtevkov"], 2)

    def test_vec_hkratnih_odjemalcev(self):
        rezultati = []

        def delo():
            with odj.OdjemalecCevi(self.ime) as o:
                rezultati.append(o.zahtevaj("profil", {"uporabnik_id": "u01"})[0]["uporabnik"]["id"])

        niti = [threading.Thread(target=delo) for _ in range(8)]
        for n in niti:
            n.start()
        for n in niti:
            n.join(10)
        self.assertEqual(rezultati, ["u01"] * 8)

    def test_veliko_sporocilo(self):
        """Odgovor, daljši od medpomnilnika cevi (64 KiB), se prebere v več delih."""
        t = copy.deepcopy(odj.PRIMER_TRENINGA)
        t["vaje"] = [{"vaja_id": "v01", "serije": [{"ponovitve": 5, "teza": 100}] * 15}] * 15
        with odj.OdjemalecCevi(self.ime) as o:
            r, _ = o.zahtevaj("analiziraj", t)
        self.assertEqual(r["povzetek"]["serije"], 225)


class TestNedosegljivStreznik(unittest.TestCase):
    def test_strežnik_ni_zagnan(self):
        cakanja = []
        o = odj.OdjemalecCevi(nova_cev(), cas_povezave=0.5, ob_cakanju=lambda *a: cakanja.append(a))
        zacetek = time.monotonic()
        with self.assertRaises(odj.StreznikNiNaVoljo):
            o.zahtevaj("pozdrav")
        self.assertLess(time.monotonic() - zacetek, 2)  # ne obvisi
        self.assertGreater(len(cakanja), 1)  # poskušal je večkrat

    def test_strežnik_se_zažene_kasneje(self):
        ime = nova_cev()
        streznik = []
        threading.Timer(0.6, lambda: streznik.append(zazeni(ime))).start()
        try:
            with odj.OdjemalecCevi(ime, cas_povezave=5) as o:
                pozdrav, _ = o.zahtevaj("pozdrav")
            self.assertEqual(pozdrav["cev"], ime)
        finally:
            for s in streznik:
                s.ustavi()

    def test_ponovna_povezava_po_ponovnem_zagonu(self):
        ime = nova_cev()
        prvi = zazeni(ime)
        o = odj.OdjemalecCevi(ime, cas_povezave=3)
        try:
            pid1 = o.zahtevaj("pozdrav")[0]["zagnan"]
            prvi.ustavi()
            time.sleep(0.8)  # niti strežnika zaprejo cevi
            drugi = zazeni(ime)
            pozdrav, _ = o.zahtevaj("pozdrav")  # stara povezava je mrtva: odjemalec se poveže znova
            self.assertEqual(pozdrav["obdelanih_zahtevkov"], 0)
            self.assertIsNotNone(pid1)
            self.assertGreaterEqual(o.ponovnih_povezav, 1)
            drugi.ustavi()
        finally:
            o.zapri()

    def test_drugi_streznik_na_isti_cevi(self):
        """FILE_FLAG_FIRST_PIPE_INSTANCE: drug strežnik ne more prevzeti iste cevi."""
        ime = nova_cev()
        prvi = zazeni(ime)
        drugi = zazeni(ime)
        try:
            self.assertIsNone(prvi.napaka)
            self.assertIn("ni mogoče ustvariti", drugi.napaka)
        finally:
            prvi.ustavi()

    def test_casovna_omejitev_odgovora(self):
        ime = nova_cev()
        s = zazeni(ime, zakasnitev_ms=1500)
        try:
            with odj.OdjemalecCevi(ime, cas_odgovora=0.3) as o:
                with self.assertRaises(odj.StreznikNiNaVoljo):
                    o.zahtevaj("pozdrav")
        finally:
            s.ustavi()


if __name__ == "__main__":
    unittest.main()
