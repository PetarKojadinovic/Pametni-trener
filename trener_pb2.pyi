from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Uporabnik(_message.Message):
    __slots__ = ("id", "ime", "priimek", "email", "datum_registracije", "cilj", "teza")
    ID_FIELD_NUMBER: _ClassVar[int]
    IME_FIELD_NUMBER: _ClassVar[int]
    PRIIMEK_FIELD_NUMBER: _ClassVar[int]
    EMAIL_FIELD_NUMBER: _ClassVar[int]
    DATUM_REGISTRACIJE_FIELD_NUMBER: _ClassVar[int]
    CILJ_FIELD_NUMBER: _ClassVar[int]
    TEZA_FIELD_NUMBER: _ClassVar[int]
    id: str
    ime: str
    priimek: str
    email: str
    datum_registracije: str
    cilj: str
    teza: float
    def __init__(self, id: _Optional[str] = ..., ime: _Optional[str] = ..., priimek: _Optional[str] = ..., email: _Optional[str] = ..., datum_registracije: _Optional[str] = ..., cilj: _Optional[str] = ..., teza: _Optional[float] = ...) -> None: ...

class Vaja(_message.Message):
    __slots__ = ("id", "ime", "misicna_skupina", "oprema", "tezavnost", "opis")
    ID_FIELD_NUMBER: _ClassVar[int]
    IME_FIELD_NUMBER: _ClassVar[int]
    MISICNA_SKUPINA_FIELD_NUMBER: _ClassVar[int]
    OPREMA_FIELD_NUMBER: _ClassVar[int]
    TEZAVNOST_FIELD_NUMBER: _ClassVar[int]
    OPIS_FIELD_NUMBER: _ClassVar[int]
    id: str
    ime: str
    misicna_skupina: str
    oprema: str
    tezavnost: int
    opis: str
    def __init__(self, id: _Optional[str] = ..., ime: _Optional[str] = ..., misicna_skupina: _Optional[str] = ..., oprema: _Optional[str] = ..., tezavnost: _Optional[int] = ..., opis: _Optional[str] = ...) -> None: ...

class Trening(_message.Message):
    __slots__ = ("id", "datum", "uporabnik_id", "uporabnik", "vaja", "serije", "ponovitve", "teza_bremena", "trajanje_min")
    ID_FIELD_NUMBER: _ClassVar[int]
    DATUM_FIELD_NUMBER: _ClassVar[int]
    UPORABNIK_ID_FIELD_NUMBER: _ClassVar[int]
    UPORABNIK_FIELD_NUMBER: _ClassVar[int]
    VAJA_FIELD_NUMBER: _ClassVar[int]
    SERIJE_FIELD_NUMBER: _ClassVar[int]
    PONOVITVE_FIELD_NUMBER: _ClassVar[int]
    TEZA_BREMENA_FIELD_NUMBER: _ClassVar[int]
    TRAJANJE_MIN_FIELD_NUMBER: _ClassVar[int]
    id: str
    datum: str
    uporabnik_id: str
    uporabnik: str
    vaja: Vaja
    serije: int
    ponovitve: int
    teza_bremena: float
    trajanje_min: int
    def __init__(self, id: _Optional[str] = ..., datum: _Optional[str] = ..., uporabnik_id: _Optional[str] = ..., uporabnik: _Optional[str] = ..., vaja: _Optional[_Union[Vaja, _Mapping]] = ..., serije: _Optional[int] = ..., ponovitve: _Optional[int] = ..., teza_bremena: _Optional[float] = ..., trajanje_min: _Optional[int] = ...) -> None: ...

class SeznamUporabnikovZahtevek(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class SeznamVajZahtevek(_message.Message):
    __slots__ = ("misicna_skupina", "oprema")
    MISICNA_SKUPINA_FIELD_NUMBER: _ClassVar[int]
    OPREMA_FIELD_NUMBER: _ClassVar[int]
    misicna_skupina: str
    oprema: str
    def __init__(self, misicna_skupina: _Optional[str] = ..., oprema: _Optional[str] = ...) -> None: ...

class TreningiZahtevek(_message.Message):
    __slots__ = ("uporabnik_id", "misicna_skupina", "od", "do")
    UPORABNIK_ID_FIELD_NUMBER: _ClassVar[int]
    MISICNA_SKUPINA_FIELD_NUMBER: _ClassVar[int]
    OD_FIELD_NUMBER: _ClassVar[int]
    DO_FIELD_NUMBER: _ClassVar[int]
    uporabnik_id: str
    misicna_skupina: str
    od: str
    do: str
    def __init__(self, uporabnik_id: _Optional[str] = ..., misicna_skupina: _Optional[str] = ..., od: _Optional[str] = ..., do: _Optional[str] = ...) -> None: ...

class StatistikaZahtevek(_message.Message):
    __slots__ = ("uporabnik_id",)
    UPORABNIK_ID_FIELD_NUMBER: _ClassVar[int]
    uporabnik_id: str
    def __init__(self, uporabnik_id: _Optional[str] = ...) -> None: ...

class SpremljanjeZahtevek(_message.Message):
    __slots__ = ("uporabnik_id", "zamik_ms")
    UPORABNIK_ID_FIELD_NUMBER: _ClassVar[int]
    ZAMIK_MS_FIELD_NUMBER: _ClassVar[int]
    uporabnik_id: str
    zamik_ms: int
    def __init__(self, uporabnik_id: _Optional[str] = ..., zamik_ms: _Optional[int] = ...) -> None: ...

class SeznamUporabnikovOdgovor(_message.Message):
    __slots__ = ("uporabniki",)
    UPORABNIKI_FIELD_NUMBER: _ClassVar[int]
    uporabniki: _containers.RepeatedCompositeFieldContainer[Uporabnik]
    def __init__(self, uporabniki: _Optional[_Iterable[_Union[Uporabnik, _Mapping]]] = ...) -> None: ...

class SeznamVajOdgovor(_message.Message):
    __slots__ = ("vaje",)
    VAJE_FIELD_NUMBER: _ClassVar[int]
    vaje: _containers.RepeatedCompositeFieldContainer[Vaja]
    def __init__(self, vaje: _Optional[_Iterable[_Union[Vaja, _Mapping]]] = ...) -> None: ...

class TreningiOdgovor(_message.Message):
    __slots__ = ("treningi", "stevilo")
    TRENINGI_FIELD_NUMBER: _ClassVar[int]
    STEVILO_FIELD_NUMBER: _ClassVar[int]
    treningi: _containers.RepeatedCompositeFieldContainer[Trening]
    stevilo: int
    def __init__(self, treningi: _Optional[_Iterable[_Union[Trening, _Mapping]]] = ..., stevilo: _Optional[int] = ...) -> None: ...

class VolumenSkupine(_message.Message):
    __slots__ = ("misicna_skupina", "volumen_kg")
    MISICNA_SKUPINA_FIELD_NUMBER: _ClassVar[int]
    VOLUMEN_KG_FIELD_NUMBER: _ClassVar[int]
    misicna_skupina: str
    volumen_kg: float
    def __init__(self, misicna_skupina: _Optional[str] = ..., volumen_kg: _Optional[float] = ...) -> None: ...

class StatistikaOdgovor(_message.Message):
    __slots__ = ("uporabnik", "stevilo_treningov", "skupaj_minut", "skupni_volumen_kg", "najvecja_teza", "najljubsa_vaja", "po_skupinah")
    UPORABNIK_FIELD_NUMBER: _ClassVar[int]
    STEVILO_TRENINGOV_FIELD_NUMBER: _ClassVar[int]
    SKUPAJ_MINUT_FIELD_NUMBER: _ClassVar[int]
    SKUPNI_VOLUMEN_KG_FIELD_NUMBER: _ClassVar[int]
    NAJVECJA_TEZA_FIELD_NUMBER: _ClassVar[int]
    NAJLJUBSA_VAJA_FIELD_NUMBER: _ClassVar[int]
    PO_SKUPINAH_FIELD_NUMBER: _ClassVar[int]
    uporabnik: Uporabnik
    stevilo_treningov: int
    skupaj_minut: int
    skupni_volumen_kg: float
    najvecja_teza: float
    najljubsa_vaja: str
    po_skupinah: _containers.RepeatedCompositeFieldContainer[VolumenSkupine]
    def __init__(self, uporabnik: _Optional[_Union[Uporabnik, _Mapping]] = ..., stevilo_treningov: _Optional[int] = ..., skupaj_minut: _Optional[int] = ..., skupni_volumen_kg: _Optional[float] = ..., najvecja_teza: _Optional[float] = ..., najljubsa_vaja: _Optional[str] = ..., po_skupinah: _Optional[_Iterable[_Union[VolumenSkupine, _Mapping]]] = ...) -> None: ...

class NapredekTreninga(_message.Message):
    __slots__ = ("trening", "zaporedna", "skupaj", "sprotni_volumen_kg", "sprotne_minute")
    TRENING_FIELD_NUMBER: _ClassVar[int]
    ZAPOREDNA_FIELD_NUMBER: _ClassVar[int]
    SKUPAJ_FIELD_NUMBER: _ClassVar[int]
    SPROTNI_VOLUMEN_KG_FIELD_NUMBER: _ClassVar[int]
    SPROTNE_MINUTE_FIELD_NUMBER: _ClassVar[int]
    trening: Trening
    zaporedna: int
    skupaj: int
    sprotni_volumen_kg: float
    sprotne_minute: int
    def __init__(self, trening: _Optional[_Union[Trening, _Mapping]] = ..., zaporedna: _Optional[int] = ..., skupaj: _Optional[int] = ..., sprotni_volumen_kg: _Optional[float] = ..., sprotne_minute: _Optional[int] = ...) -> None: ...
