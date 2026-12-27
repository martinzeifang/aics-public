"""D-Trust sign-me — dünne CSC-Konfiguration (S8, #2195).

Kein eigener Adapter: sign-me spricht CSC v2, also ist es eine
Konfiguration von :class:`shared.signatur.anbieter.csc_generisch.CscAnbieter`
(Endpunkte/Scopes/Land). Ein weiterer QTSP (Namirial, InfoCert …) ist genauso
eine kurze Datei wie diese — das ist der Sinn des offenen Backbones.

D-Trust steht auf der EU Trusted List; sign-me ist gerichtstauglich (Gutachten,
§130a ZPO) und per-Use abrechenbar.
"""
from __future__ import annotations

from shared.signatur.anbieter.csc_generisch import CscAnbieter


class DTrustSignMe(CscAnbieter):
    name = "dtrust_signme"
    anzeigename = "D-Trust sign-me (QES)"
    laender = frozenset({"DE"})
    #: Bekannte Endpunkte (#2254); andere Hosts nur über die Egress-Liste.
    BEKANNTE_HOSTS: tuple[str, ...] = ("sign-me.de", "d-trust.net")

    @classmethod
    def aus_config(cls, name: str = "dtrust_signme") -> "DTrustSignMe":
        return super().aus_config(name)  # type: ignore[return-value]
