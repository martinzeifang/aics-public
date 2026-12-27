# API-Tokens und KI-Assistent

Ab **8.10.0-beta.1** können Programme und KI-Assistenten mit einem eigenen,
begrenzten Zugang auf die Suite zugreifen. In dieser Version **nur lesend**.

## Token anlegen

**Administration → API-Tokens → Token anlegen** (Berechtigung `admin:users`).

| Angabe | Bedeutung |
|---|---|
| Benutzerkonto | Das Token kann nie mehr als dieses Konto. Empfohlen: ein eigenes Konto für den Assistenten, zum Beispiel mit der Rolle `viewer`. |
| Firmen | Nur die ausgewählten. „Alle Firmen“ schließt künftige ein. |
| Module | Nur die ausgewählten. Das Modul „Firmen“ liefert auch die modulübergreifende Übersicht einer Firma. |
| Projekte | Optional. Dann sind nur noch diese Projekte erreichbar, keine Firmenübersicht. |
| Export | Optional: Berichte und Dateien herunterladen. |
| Laufzeit | 1 bis 90 Tage. Unbegrenzte Tokens gibt es nicht. |
| IP-Netze | Optional. Zugriffe von anderen Adressen werden abgelehnt. |
| Wer verarbeitet die Daten | Bei einem Cloud-Modell ist eine Bestätigung nötig. |

Zum Anlegen wird Ihr Kennwort oder 2FA-Code verlangt. Das Token wird **einmal**
angezeigt; die Suite speichert nur einen Hash.

!!! warning "Cloud-Modelle"
    Was ein Assistent mit Cloud-Modell liest, verlässt Ihr Haus. Die Einstellung
    „Datenausgang erlauben“ der Suite greift hier nicht, weil der Assistent
    außerhalb läuft. Begrenzen Sie das Token auf Firmen, für die das zulässig ist.

## Was ein Token nicht kann

Ändern, Löschen, Freigeben, Unterschreiben, Administration, Benutzer, Vorlagen
und KI-Läufe der Suite. Gerichts- und Privatgutachten sind keiner Firma
zugeordnet und deshalb nur mit „Alle Firmen“ lesbar. Lässt sich zu einer Anfrage
keine Firma bestimmen, wird sie abgelehnt.

## Protokoll und Sperren

Jeder Zugriff wird festgehalten, auch abgelehnte: Zeit, Adresse, Pfad, Firma,
Projekt, Ergebnis und Zahl der Datensätze, aber keine Inhalte. Aufbewahrung:
180 Tage. Kann ein Zugriff nicht protokolliert werden, wird er nicht beantwortet.
Ausstellen, Sperren, neue Adressen und gehäufte Ablehnungen stehen zusätzlich im
Audit-Log.

**Sperren** wirkt sofort. „Alle Tokens sperren“ ist der Notschalter. Nach der
Wiederherstellung einer Sicherung sind alle Tokens gesperrt, weil sonst
inzwischen gesperrte wieder gültig wären.

## KI-Assistent anbinden (MCP)

Der MCP-Server liegt im Quelltext unter `tools/mcp/` und läuft auf dem Rechner
des Assistenten.

```bash
python3 -m venv ~/.aics-mcp
~/.aics-mcp/bin/pip install -r tools/mcp/requirements.txt
install -m 600 /dev/null ~/.aics-token    # Token danach mit einem Editor eintragen
AICS_URL=https://suite.example.com AICS_API_TOKEN_FILE=~/.aics-token \
  ~/.aics-mcp/bin/python tools/mcp/aics_mcp.py --pruefen
```

Eintrag für MCP-fähige Assistenten:

```json
{
  "mcpServers": {
    "aics": {
      "command": "/home/ich/.aics-mcp/bin/python",
      "args": ["/pfad/zu/tools/mcp/aics_mcp.py"],
      "env": {
        "AICS_URL": "https://suite.example.com",
        "AICS_API_TOKEN_FILE": "/home/ich/.aics-token",
        "AICS_CA_BUNDLE": "/pfad/zur/eigenen-ca.pem"
      }
    }
  }
}
```

`AICS_CA_BUNDLE` ist nur bei einer eigenen Zertifizierungsstelle nötig.

## Eigene Programme

Das Token wird gegen ein JWT getauscht, das zehn Minuten gilt:

```bash
curl -s -X POST https://suite.example.com/api/auth/token \
  -H "Authorization: Bearer $AICS_API_TOKEN"
```

Mit dem `access_token` der Antwort werden die Leserouten aufgerufen. Bei HTTP 401
neu tauschen, bei 403 nennt `code` den Grund.
