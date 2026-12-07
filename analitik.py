"""Domenska logika analize treninga (neodvisna od načina prenosa).

Uporabljata jo strežnik poimenovane cevi (cevi_streznik.py) in delavci
RabbitMQ (rabbit_storitve.py): trening se primerja z zgodovino uporabnika
iz data/*.xml (1RM, osebni rekordi, volumen, skladnost s ciljem, ACWR).
"""

import threading
from collections import defaultdict
from datetime import date

import main as podatki

# Razpon ponovitev, ki ustreza cilju uporabnika (cilj iz uporabniki.xml).
RAZPON_CILJA = {
    "moč": (1, 6),
    "mišična masa": (6, 12),
    "hujšanje": (10, 20),
    "splošna kondicija": (8, 15),
}
# Pasovi razmerja akutne (7 dni) in kronične (28 dni) obremenitve.
PASOVI_ACWR = [(0.8, "nizka"), (1.3, "optimalna"), (1.5, "povišana"), (float("inf"), "tveganje")]
OPREMA_Z_LASTNO_TEZO = {"brez", "drog"}


class NapakaZahtevka(Exception):
    def __init__(self, koda, sporocilo, polja=None):
        super().__init__(sporocilo)
        self.koda, self.sporocilo, self.polja = koda, sporocilo, polja or []


def ocena_1rm(teza, ponovitve):
    """Ocena največje enkratne ponovitve po Epleyju: teža * (1 + ponovitve / 30)."""
    if not teza:
        return None
    return round(teza if ponovitve == 1 else teza * (1 + ponovitve / 30), 1)


def pas_acwr(razmerje):
    return next(ime for meja, ime in PASOVI_ACWR if razmerje < meja)


# ---------- analiza ----------

class Analitik:
    """Domenska logika; neodvisna od cevi, zato jo lahko preizkusimo neposredno."""

    def __init__(self, mapa=podatki.DATA_DIR):
        self.uporabniki = {u.id: u for u in podatki.preberi_uporabnike(mapa / "uporabniki.xml")}
        self.vaje = {v.id: v for v in podatki.preberi_vaje(mapa / "vaje.xml")}
        # zgodovina: en zapis na vajo na dan -> {datum, vaja_id, serije: [(ponovitve, teza)], minute}
        self.zgodovina = defaultdict(list)
        for t in podatki.preberi_treninge(mapa / "treningi.xml"):
            if t.uporabnik_id in self.uporabniki and t.vaja_id in self.vaje:
                self.zgodovina[t.uporabnik_id].append({
                    "datum": t.datum, "vaja_id": t.vaja_id, "vir": t.id, "minute": t.trajanje_min,
                    "serije": [(t.ponovitve, t.teza_bremena)] * t.serije,
                })
        self.shranjeni = 0
        self.kljucavnica = threading.Lock()

    def je_lastna_teza(self, vaja_id):
        return self.vaje[vaja_id].oprema in OPREMA_Z_LASTNO_TEZO

    # ----- ukazi -----

    def katalog(self, _):
        return {
            "uporabniki": [{"id": u.id, "ime": f"{u.ime} {u.priimek}", "cilj": u.cilj, "teza": u.teza,
                            "razpon_ponovitev": RAZPON_CILJA.get(u.cilj)} for u in self.uporabniki.values()],
            "vaje": [{"id": v.id, "ime": v.ime, "misicna_skupina": v.misicna_skupina, "oprema": v.oprema,
                      "lastna_teza": self.je_lastna_teza(v.id)} for v in self.vaje.values()],
        }

    def profil(self, p):
        u = self._uporabnik(p.get("uporabnik_id"))
        with self.kljucavnica:
            zapisi = sorted(self.zgodovina[u.id], key=lambda z: z["datum"])
        rekordi = {}
        for z in zapisi:
            for ponovitve, teza in z["serije"]:
                vrednost = ocena_1rm(teza, ponovitve) if not self.je_lastna_teza(z["vaja_id"]) else ponovitve
                if vrednost and vrednost > rekordi.get(z["vaja_id"], {}).get("vrednost", 0):
                    rekordi[z["vaja_id"]] = {"vaja_id": z["vaja_id"], "ime": self.vaje[z["vaja_id"]].ime,
                                             "vrednost": vrednost, "datum": z["datum"].isoformat(),
                                             "enota": "ponovitev" if self.je_lastna_teza(z["vaja_id"]) else "kg (1RM)"}
        return {
            "uporabnik": {"id": u.id, "ime": f"{u.ime} {u.priimek}", "cilj": u.cilj, "teza": u.teza},
            "stevilo_zapisov": len(zapisi),
            "dni_vadbe": len({z["datum"] for z in zapisi}),
            "zadnji_trening": zapisi[-1]["datum"].isoformat() if zapisi else None,
            "skupaj_minut": sum(z["minute"] for z in zapisi),
            "rekordi": sorted(rekordi.values(), key=lambda r: r["ime"]),
        }

    def analiziraj(self, p):
        """Analiza opravljenega treninga; ob shrani=true se trening doda v zgodovino."""
        u, datum, minute, obcutek, vnosi = self._preveri_trening(p)
        with self.kljucavnica:
            prej = [z for z in self.zgodovina[u.id] if z["datum"] < datum]
            vsi_do_danes = [z for z in self.zgodovina[u.id] if z["datum"] <= datum]
        razpon = RAZPON_CILJA.get(u.cilj, (6, 12))
        opozorila, po_vajah = [], []
        po_skupinah = defaultdict(lambda: {"volumen_kg": 0.0, "serije": 0})
        v_razponu = vseh_serij = vseh_ponovitev = 0

        for vnos in vnosi:
            vaja = self.vaje[vnos["vaja_id"]]
            lastna = self.je_lastna_teza(vaja.id)
            serije = vnos["serije"]
            volumen = sum(r * (t or 0) for r, t in serije)
            skupina = po_skupinah[vaja.misicna_skupina]
            skupina["volumen_kg"] += volumen
            skupina["serije"] += len(serije)
            vseh_serij += len(serije)
            vseh_ponovitev += sum(r for r, _ in serije)
            v_razponu += sum(razpon[0] <= r <= razpon[1] for r, _ in serije)

            zgodovina_vaje = [s for z in prej if z["vaja_id"] == vaja.id for s in z["serije"]]
            rezultat = {"vaja_id": vaja.id, "ime": vaja.ime, "misicna_skupina": vaja.misicna_skupina,
                        "lastna_teza": lastna, "serije": len(serije),
                        "ponovitve": sum(r for r, _ in serije), "volumen_kg": round(volumen, 1)}
            if lastna and not any(t for _, t in serije):
                # vaje z lastno težo primerjamo po največ ponovitvah v seriji
                najvec = max(r for r, _ in serije)
                prejsnje = max((r for r, _ in zgodovina_vaje), default=None)
                rezultat.update(merilo="ponovitve", vrednost=najvec, prejsnja=prejsnje)
            else:
                ocene = [ocena_1rm(t, r) for r, t in serije if t]
                najboljsa = max(ocene)
                prejsnje = max((ocena_1rm(t, r) for r, t in zgodovina_vaje if t), default=None)
                osnova = max(najboljsa, prejsnje or 0)
                intenzivnost = sum(t / osnova for _, t in serije if t) / len(ocene)
                rezultat.update(merilo="1rm_kg", vrednost=najboljsa, prejsnja=prejsnje,
                                intenzivnost_pct=round(100 * intenzivnost))
                if max(r for r, _ in serije) > 12:
                    opozorila.append(f"{vaja.ime}: pri več kot 12 ponovitvah je ocena 1RM manj zanesljiva.")
            prejsnja = rezultat["prejsnja"]
            rezultat["rekord"] = prejsnja is None or rezultat["vrednost"] > prejsnja
            rezultat["prvic"] = prejsnja is None
            if prejsnja:
                sprememba = 100 * (rezultat["vrednost"] - prejsnja) / prejsnja
                rezultat["sprememba_pct"] = round(sprememba, 1)
                if sprememba > 15:
                    opozorila.append(f"{vaja.ime}: napredek {sprememba:.0f} % od zadnjega rekorda je "
                                     f"nenavadno velik – preveri vnos teže in ponovitev.")
            po_vajah.append(rezultat)

        for ime, s in po_skupinah.items():
            if s["serije"] > 12:
                opozorila.append(f"Mišična skupina {ime}: {s['serije']} serij v enem treningu je veliko "
                                 f"(priporočeno največ 10–12).")

        obremenitev = self._obremenitev(vsi_do_danes, datum, minute)
        if obremenitev["pas"] == "tveganje":
            opozorila.append(f"Akutna obremenitev je {obremenitev['razmerje']}× kronične – večje tveganje "
                             f"za poškodbo, naslednji trening naj bo lažji.")
        if obcutek >= 9 and obremenitev["pas"] in ("povišana", "tveganje"):
            opozorila.append("Visok občutek napora ob povišani obremenitvi: priporočen je dan počitka.")

        skladnost = round(100 * v_razponu / vseh_serij)
        rekordi = [v["ime"] for v in po_vajah if v["rekord"] and not v["prvic"]]
        priporocila = self._priporocila(u, razpon, skladnost, rekordi, obremenitev)
        skupni_volumen = sum(v["volumen_kg"] for v in po_vajah)

        shranjen_id = None
        if p.get("shrani"):
            with self.kljucavnica:
                self.shranjeni += 1
                shranjen_id = f"c{self.shranjeni:03d}"
                for vnos in vnosi:
                    self.zgodovina[u.id].append({"datum": datum, "vaja_id": vnos["vaja_id"], "vir": shranjen_id,
                                                 "minute": minute / len(vnosi), "serije": vnos["serije"]})

        return {
            "uporabnik": {"id": u.id, "ime": f"{u.ime} {u.priimek}", "cilj": u.cilj},
            "datum": datum.isoformat(),
            "povzetek": {
                "volumen_kg": round(skupni_volumen, 1),
                "serije": vseh_serij,
                "ponovitve": vseh_ponovitev,
                "trajanje_min": minute,
                "gostota_kg_min": round(skupni_volumen / minute, 1),
                "obremenitev_srpe": obcutek * minute,  # session-RPE (Foster): občutek napora x minute
                "skladnost_s_ciljem_pct": skladnost,
                "razpon_cilja": list(razpon),
                "osebnih_rekordov": len(rekordi),
            },
            "po_vajah": po_vajah,
            "po_skupinah": [{"misicna_skupina": k, "volumen_kg": round(v["volumen_kg"], 1), "serije": v["serije"]}
                            for k, v in sorted(po_skupinah.items(), key=lambda x: -x[1]["serije"])],
            "obremenitev": obremenitev,
            "opozorila": opozorila,
            "priporocila": priporocila,
            "shranjen_id": shranjen_id,
        }

    # ----- pomožne -----

    def _obremenitev(self, zapisi, datum, minute):
        """ACWR iz minut vadbe: zadnjih 7 dni proti tedenskemu povprečju zadnjih 28 dni."""
        dnevno = defaultdict(float)
        for z in zapisi:
            dnevno[z["datum"]] += z["minute"]
        dnevno[datum] += minute
        tedni = [round(sum(m for d, m in dnevno.items() if 0 <= (datum - d).days - 7 * i < 7))
                 for i in range(4)]  # tedni[0] = zadnjih 7 dni
        akutna, kronicna = tedni[0], sum(tedni) / 4
        rezultat = {"akutna_min": akutna, "kronicna_min": round(kronicna, 1),
                    "tedni_min": list(reversed(tedni)), "razmerje": None, "pas": "premalo zgodovine"}
        if any(tedni[1:]):  # brez prejšnjih tednov razmerje nima pomena
            rezultat["razmerje"] = round(akutna / kronicna, 2)
            rezultat["pas"] = pas_acwr(rezultat["razmerje"])
        return rezultat

    def _priporocila(self, u, razpon, skladnost, rekordi, obremenitev):
        p = []
        if skladnost < 50:
            p.append(f"Cilj »{u.cilj}«: večina serij naj ima {razpon[0]}–{razpon[1]} ponovitev "
                     f"(zdaj {skladnost} % serij).")
        else:
            p.append(f"Trening je skladen s ciljem »{u.cilj}« ({skladnost} % serij v razponu "
                     f"{razpon[0]}–{razpon[1]} ponovitev).")
        if rekordi:
            p.append("Nov osebni rekord: " + ", ".join(rekordi) + ". Naslednjič povečaj breme za 2,5–5 %.")
        if obremenitev["pas"] == "nizka":
            p.append("Obremenitev je nižja od običajne – postopno dodaj trening ali minute vadbe.")
        elif obremenitev["pas"] == "premalo zgodovine":
            p.append("Za oceno obremenitve shrani treninge vsaj dveh različnih tednov.")
        return p

    def _uporabnik(self, uporabnik_id):
        if uporabnik_id not in self.uporabniki:
            raise NapakaZahtevka("NI_NAJDENO", f"Uporabnik '{uporabnik_id}' ne obstaja", ["uporabnik_id"])
        return self.uporabniki[uporabnik_id]

    def _preveri_trening(self, p):
        """Preveri vse vhodne podatke naenkrat in vrne seznam vseh napačnih polj."""
        napake = []
        u = self._uporabnik(p.get("uporabnik_id"))
        try:
            datum = date.fromisoformat(str(p.get("datum")))
        except ValueError:
            napake.append("datum: pričakovan YYYY-MM-DD")
            datum = None
        minute, obcutek = p.get("trajanje_min"), p.get("obcutek")
        if not isinstance(minute, int) or not 1 <= minute <= 300:
            napake.append("trajanje_min: celo število 1–300")
        if not isinstance(obcutek, int) or not 1 <= obcutek <= 10:
            napake.append("obcutek: celo število 1–10 (lestvica RPE)")
        vnosi = p.get("vaje")
        if not isinstance(vnosi, list) or not 1 <= len(vnosi) <= 15:
            napake.append("vaje: seznam z 1–15 vajami")
            vnosi = []
        ociscene = []
        for i, vnos in enumerate(vnosi):
            vaja_id = vnos.get("vaja_id") if isinstance(vnos, dict) else None
            if vaja_id not in self.vaje:
                napake.append(f"vaje[{i}].vaja_id: neznana vaja '{vaja_id}'")
                continue
            serije = vnos.get("serije")
            if not isinstance(serije, list) or not 1 <= len(serije) <= 15:
                napake.append(f"vaje[{i}].serije: seznam z 1–15 serijami")
                continue
            ocisceno = []
            for j, s in enumerate(serije):
                r = s.get("ponovitve") if isinstance(s, dict) else None
                t = s.get("teza") if isinstance(s, dict) else None
                if not isinstance(r, int) or not 1 <= r <= 100:
                    napake.append(f"vaje[{i}].serije[{j}].ponovitve: celo število 1–100")
                if t is not None and (not isinstance(t, (int, float)) or not 0 <= t <= 500):
                    napake.append(f"vaje[{i}].serije[{j}].teza: število 0–500 kg ali null")
                elif not t and not self.je_lastna_teza(vaja_id):
                    napake.append(f"vaje[{i}].serije[{j}].teza: vaja '{self.vaje[vaja_id].ime}' zahteva breme")
                ocisceno.append((r, float(t) if t else None))
            ociscene.append({"vaja_id": vaja_id, "serije": ocisceno})
        if napake:
            raise NapakaZahtevka("NEVELJAVEN_VNOS", f"Neveljavnih polj: {len(napake)}", napake)
        return u, datum, minute, obcutek, ociscene
