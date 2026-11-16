"""Preizkusi gRPC storitve: strežnik teče v istem procesu na prostih vratih."""

import unittest

import grpc

import grpc_odjemalec
import grpc_streznik


class TestGrpc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.streznik, vrata = grpc_streznik.ustvari_streznik("127.0.0.1:0")
        cls.streznik.start()
        cls.o = grpc_odjemalec.Odjemalec(f"127.0.0.1:{vrata}")

    @classmethod
    def tearDownClass(cls):
        cls.o.zapri()
        cls.streznik.stop(grace=None)

    def test_uporabniki(self):
        uporabniki = self.o.uporabniki().uporabniki
        self.assertEqual(len(uporabniki), 12)
        self.assertEqual(uporabniki[0].id, "u01")

    def test_vaje_filter(self):
        vse = self.o.vaje().vaje
        noge = self.o.vaje(skupina="noge").vaje
        self.assertEqual(len(vse), 15)
        self.assertTrue(noge and all(v.misicna_skupina == "noge" for v in noge))

    def test_treningi_filter_in_lastna_teza(self):
        odg = self.o.treningi(uporabnik_id="u01")
        self.assertEqual(odg.stevilo, len(odg.treningi))
        self.assertTrue(all(t.uporabnik_id == "u01" for t in odg.treningi))
        vsi = self.o.treningi().treningi
        self.assertEqual(len(vsi), 18)
        # vsaj en trening brez bremena: polje optional ni nastavljeno
        self.assertTrue(any(not t.HasField("teza_bremena") for t in vsi))
        datumi = [t.datum for t in vsi]
        self.assertEqual(datumi, sorted(datumi))

    def test_treningi_neveljaven_datum(self):
        with self.assertRaises(grpc.RpcError) as ctx:
            self.o.treningi(od="15.9.2026")
        self.assertEqual(ctx.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)

    def test_statistika(self):
        st = self.o.statistika("u01")
        treningi = self.o.treningi(uporabnik_id="u01").treningi
        self.assertEqual(st.stevilo_treningov, len(treningi))
        self.assertEqual(st.skupaj_minut, sum(t.trajanje_min for t in treningi))
        self.assertAlmostEqual(st.skupni_volumen_kg, sum(g.volumen_kg for g in st.po_skupinah))

    def test_statistika_neznan_uporabnik(self):
        with self.assertRaises(grpc.RpcError) as ctx:
            self.o.statistika("u99")
        self.assertEqual(ctx.exception.code(), grpc.StatusCode.NOT_FOUND)

    def test_tok(self):
        sporocila = list(self.o.spremljaj(zamik_ms=1))
        self.assertEqual(len(sporocila), 18)
        self.assertEqual([s.zaporedna for s in sporocila], list(range(1, 19)))
        self.assertEqual(sporocila[-1].sprotne_minute, sum(s.trening.trajanje_min for s in sporocila))
        volumni = [s.sprotni_volumen_kg for s in sporocila]
        self.assertEqual(volumni, sorted(volumni))  # sprotni seštevek nikoli ne pade

    def test_tok_preklic(self):
        tok = self.o.spremljaj(zamik_ms=200)
        next(tok)
        tok.cancel()
        with self.assertRaises(grpc.RpcError) as ctx:
            list(tok)
        self.assertEqual(ctx.exception.code(), grpc.StatusCode.CANCELLED)


if __name__ == "__main__":
    unittest.main()
