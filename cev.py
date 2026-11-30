"""Prenos sporočil po poimenovani cevi (Windows named pipe) – skupno strežniku in odjemalcu.

Cev je dvosmerna (PIPE_ACCESS_DUPLEX) in deluje v načinu sporočil
(PIPE_TYPE_MESSAGE): vsak zapis je eno celotno sporočilo, zato meja med
sporočili ni treba označevati posebej. Vsebina sporočila je JSON v UTF-8.

Vse operacije so prekrivne (overlapped), da lahko branje in čakanje na
odjemalca prekinemo s časovno omejitvijo, namesto da bi nit obvisela.
"""

import json
import os

import pywintypes
import win32event
import win32file
import win32pipe
import winerror

IME_CEVI = os.environ.get("PAMETNI_CEV", r"\\.\pipe\PametniTrener")
VELIKOST_MEDPOMNILNIKA = 64 * 1024
NAJVECJE_SPOROCILO = 1024 * 1024  # 1 MiB; večja sporočila zavrnemo
PIPE_REJECT_REMOTE_CLIENTS = 0x00000008  # samo lokalni odjemalci
FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000  # pywin32 konstante ne izvozi

# napake, ki pomenijo, da je druga stran zaprla cev
NAPAKE_PREKINITVE = {
    winerror.ERROR_BROKEN_PIPE,      # 109
    winerror.ERROR_NO_DATA,          # 232 cev se zapira
    winerror.ERROR_PIPE_NOT_CONNECTED,  # 233
    winerror.ERROR_OPERATION_ABORTED,   # 995 (CancelIo)
}


class CevPrekinjena(ConnectionError):
    """Druga stran je zaprla cev."""


class CasPotekel(TimeoutError):
    """Operacija na cevi se ni končala v časovni omejitvi."""


class Prekrivna:
    """Struktura OVERLAPPED z dogodkom, ki ga uporabljamo za eno operacijo naenkrat."""

    def __init__(self):
        self.ovl = pywintypes.OVERLAPPED()
        self.ovl.hEvent = win32event.CreateEvent(None, True, False, None)

    def pocakaj(self, rocaj, cas_ms, ustavi=None):
        """Počaka na konec operacije; vrne število prenesenih bajtov.

        cas_ms=None pomeni neomejeno, vendar se vsake pol sekunde preveri
        `ustavi()`, da se strežnik lahko lepo zaustavi.
        """
        preostalo = cas_ms
        while True:
            korak = 500 if preostalo is None else min(500, preostalo)
            if win32event.WaitForSingleObject(self.ovl.hEvent, korak) == win32event.WAIT_OBJECT_0:
                return win32file.GetOverlappedResult(rocaj, self.ovl, False)
            if preostalo is not None:
                preostalo -= korak
            if (preostalo is not None and preostalo <= 0) or (ustavi and ustavi()):
                win32file.CancelIo(rocaj)
                try:  # počakamo, da se preklic res izvede, preden sprostimo medpomnilnik
                    win32file.GetOverlappedResult(rocaj, self.ovl, True)
                except pywintypes.error:
                    pass
                raise CasPotekel("cev: časovna omejitev je potekla")

    def zapri(self):
        win32file.CloseHandle(self.ovl.hEvent)


def _preveri_prekinitev(napaka):
    if napaka.winerror in NAPAKE_PREKINITVE:
        raise CevPrekinjena(napaka.strerror) from None
    raise napaka


def beri(rocaj, prekrivna, cas_ms=None, ustavi=None):
    """Prebere eno celotno sporočilo in ga vrne kot slovar (JSON)."""
    deli = []
    velikost = 0
    medpomnilnik = win32file.AllocateReadBuffer(VELIKOST_MEDPOMNILNIKA)
    while True:
        try:
            win32file.ReadFile(rocaj, medpomnilnik, prekrivna.ovl)
            n = prekrivna.pocakaj(rocaj, cas_ms, ustavi)
            deli.append(bytes(medpomnilnik[:n]))
            break
        except pywintypes.error as napaka:
            if napaka.winerror != winerror.ERROR_MORE_DATA:
                _preveri_prekinitev(napaka)
            # sporočilo je daljše od medpomnilnika: preberemo še preostanek
            deli.append(bytes(medpomnilnik))
            velikost += len(medpomnilnik)
            if velikost > NAJVECJE_SPOROCILO:
                raise ValueError("sporočilo je preveliko")
    return json.loads(b"".join(deli).decode("utf-8"))


def pisi(rocaj, prekrivna, sporocilo, cas_ms=5000):
    """Zapiše slovar kot eno sporočilo JSON."""
    podatki = json.dumps(sporocilo, ensure_ascii=False).encode("utf-8")
    if len(podatki) > NAJVECJE_SPOROCILO:
        raise ValueError("sporočilo je preveliko")
    try:
        win32file.WriteFile(rocaj, podatki, prekrivna.ovl)
        prekrivna.pocakaj(rocaj, cas_ms)
    except pywintypes.error as napaka:
        _preveri_prekinitev(napaka)


def ustvari_primerek(ime=IME_CEVI, prvi=False):
    """Strežniški primerek cevi; vsak odjemalec dobi svojega (neomejeno primerkov).

    prvi=True (FILE_FLAG_FIRST_PIPE_INSTANCE) zagotovi, da cevi s tem imenom
    ne uporablja že drug proces; sicer CreateNamedPipe vrne ERROR_ACCESS_DENIED.
    """
    return win32pipe.CreateNamedPipe(
        ime,
        win32pipe.PIPE_ACCESS_DUPLEX | win32file.FILE_FLAG_OVERLAPPED
        | (FILE_FLAG_FIRST_PIPE_INSTANCE if prvi else 0),
        win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_WAIT
        | PIPE_REJECT_REMOTE_CLIENTS,
        win32pipe.PIPE_UNLIMITED_INSTANCES,
        VELIKOST_MEDPOMNILNIKA,
        VELIKOST_MEDPOMNILNIKA,
        0,
        None,
    )


def odpri(ime=IME_CEVI):
    """Odjemalčeva stran: odpre obstoječo cev (sproži pywintypes.error, če je ni ali je zasedena)."""
    rocaj = win32file.CreateFile(
        ime,
        win32file.GENERIC_READ | win32file.GENERIC_WRITE,
        0,
        None,
        win32file.OPEN_EXISTING,
        win32file.FILE_FLAG_OVERLAPPED,
        None,
    )
    win32pipe.SetNamedPipeHandleState(rocaj, win32pipe.PIPE_READMODE_MESSAGE, None, None)
    return rocaj
