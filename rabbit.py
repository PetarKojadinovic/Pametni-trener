"""Dogodkovno vodilo Pametnega trenerja na RabbitMQ (AMQP 0-9-1, paket pika).

Topologija (topic exchange):

  objavitelji                     izmenjava                    vrste                       naročniki
  spletna stran  trening.dodan    ┌──────────────────┐ trening.dodan  trener.analiza    -> delavci analize (N, prefetch)
  (odprti_podatki) trening.izbrisan│ trener.dogodki   │ trening.*      trener.statistika -> storitev statistike (1)
  delavci        analiza.*        │ (topic, durable) │ #              amq.gen-… (začasna)-> vsak odprt brskalnik (SSE)
  statistika     statistika.*     └──────────────────┘ #              amq.gen-… (začasna)-> konzolni poslušalec

Vsako sporočilo je ovojnica JSON:
  {"id": "…", "tip": "trening.dodan", "cas": "2026-12-07T10:15:00", "vir": "splet", "podatki": {…}}
Tip je hkrati usmerjevalni ključ (routing key).

Naslov posrednika: okoljska spremenljivka PAMETNI_RABBIT (privzeto amqp://guest:guest@localhost:5672/).
"""

import json
import os
import uuid
from datetime import datetime

import pika

NASLOV = os.environ.get("PAMETNI_RABBIT", "amqp://guest:guest@localhost:5672/")
IZMENJAVA = "trener.dogodki"
VRSTA_ANALIZA = "trener.analiza"
VRSTA_STATISTIKA = "trener.statistika"
# vrsta -> usmerjevalni ključi, ki jo napolnijo
VEZAVE = {
    VRSTA_ANALIZA: ["trening.dodan"],
    VRSTA_STATISTIKA: ["trening.*"],
}
TIPI_UPORABNIKA = {"trening.dodan", "trening.izbrisan"}  # dogodki, ki jih sme objaviti brskalnik


class VodiloNiNaVoljo(Exception):
    """RabbitMQ ni dosegljiv ali je povezava prekinjena."""


def povezi(naslov=None, cas_povezave=3.0, heartbeat=30):
    """Odpre blokirajočo povezavo. Ob nedosegljivem posredniku sproži VodiloNiNaVoljo."""
    parametri = pika.URLParameters(naslov or NASLOV)
    parametri.socket_timeout = cas_povezave
    parametri.blocked_connection_timeout = cas_povezave
    parametri.connection_attempts = 1
    parametri.heartbeat = heartbeat
    try:
        return pika.BlockingConnection(parametri)
    except pika.exceptions.AMQPError as napaka:
        raise VodiloNiNaVoljo(f"RabbitMQ ni dosegljiv ({naslov or NASLOV}): {napaka!r}") from napaka


def pripravi_topologijo(kanal):
    """Idempotentno ustvari izmenjavo, trajne vrste in vezave (vsaka komponenta jo lahko pokliče ob zagonu)."""
    kanal.exchange_declare(IZMENJAVA, exchange_type="topic", durable=True)
    for vrsta, kljuci in VEZAVE.items():
        kanal.queue_declare(vrsta, durable=True)
        for kljuc in kljuci:
            kanal.queue_bind(vrsta, IZMENJAVA, routing_key=kljuc)


def ovojnica(tip, podatki, vir):
    return {"id": uuid.uuid4().hex[:12], "tip": tip, "cas": datetime.now().isoformat(timespec="milliseconds"),
            "vir": vir, "podatki": podatki}


def objavi(kanal, tip, podatki, vir, id_dogodka=None):
    """Objavi dogodek na izmenjavo; sporočilo je trajno (preživi ponovni zagon posrednika)."""
    dogodek = ovojnica(tip, podatki, vir)
    if id_dogodka:
        dogodek["id"] = id_dogodka
    kanal.basic_publish(
        exchange=IZMENJAVA,
        routing_key=tip,
        body=json.dumps(dogodek, ensure_ascii=False).encode("utf-8"),
        properties=pika.BasicProperties(
            content_type="application/json", content_encoding="utf-8", delivery_mode=pika.DeliveryMode.Persistent,
            message_id=dogodek["id"], type=tip, app_id=vir,
            timestamp=int(datetime.now().timestamp()),
        ),
        mandatory=False,
    )
    return dogodek


def preberi(telo):
    """Telo sporočila -> ovojnica (dict). Neveljavno sporočilo sproži ValueError."""
    dogodek = json.loads(telo.decode("utf-8"))
    if not isinstance(dogodek, dict) or not isinstance(dogodek.get("tip"), str):
        raise ValueError("Sporočilo ni ovojnica dogodka")
    return dogodek


class Objavitelj:
    """Kratkotrajna povezava za objavo enega ali nekaj dogodkov s potrditvijo posrednika (publisher confirms).

    with Objavitelj("splet") as o:
        o.objavi("trening.dodan", {...})
    """

    def __init__(self, vir, naslov=None, cas_povezave=2.0):
        self.vir, self.naslov, self.cas_povezave = vir, naslov, cas_povezave

    def __enter__(self):
        self.povezava = povezi(self.naslov, self.cas_povezave)
        self.kanal = self.povezava.channel()
        self.kanal.confirm_delivery()  # basic_publish počaka, da posrednik sporočilo sprejme
        pripravi_topologijo(self.kanal)
        return self

    def objavi(self, tip, podatki, id_dogodka=None):
        try:
            return objavi(self.kanal, tip, podatki, self.vir, id_dogodka)
        except pika.exceptions.AMQPError as napaka:
            raise VodiloNiNaVoljo(f"Objava ni uspela: {napaka!r}") from napaka

    def stanje_vrst(self):
        """Število čakajočih sporočil in naročnikov v trajnih vrstah (pasivna deklaracija)."""
        return stanje_vrst(self.kanal)

    def __exit__(self, *_):
        try:
            self.povezava.close()
        except pika.exceptions.AMQPError:
            pass


def stanje_vrst(kanal):
    stanje = {}
    for vrsta in VEZAVE:
        ok = kanal.queue_declare(vrsta, passive=True).method
        stanje[vrsta] = {"sporocil": ok.message_count, "narocnikov": ok.consumer_count}
    return stanje
