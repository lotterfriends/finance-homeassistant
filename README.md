# HA Finance: Integration für Home Assistant

Kontostände, Ausgaben und Budgets aus [HA Finance](https://github.com/lotterfriends/ha-finance) als Sensoren in Home Assistant, zum Beispiel für eine Push-Nachricht bei niedrigem Kontostand.

Die Integration liest nur. Buchungen, Budgets und Bankabrufe bleiben Sache der App.

## Voraussetzungen

- HA Finance ab 3.17, als Add-on oder eigenständig betrieben
- Home Assistant ab 2026.10

## Installation

1. *Marketplace* (früher HACS) öffnen, `https://github.com/lotterfriends/finance-homeassistant` als benutzerdefiniertes Repository der Kategorie *Integration* hinzufügen und **HA Finance** installieren. Alternativ den Ordner `custom_components/ha_finance` in den Ordner `custom_components` der Home-Assistant-Konfiguration kopieren.
2. Home Assistant neu starten.
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen → HA Finance* öffnen und die Adresse bestätigen.

Läuft HA Finance als Add-on im selben Home Assistant, ist die interne Adresse schon eingetragen. Sonst gehört dort die Adresse hin, unter der die App im Browser erscheint.

Verlangt die App eine Anmeldung, fragt die Integration nach Benutzername und Passwort. Am besten bekommt Home Assistant einen eigenen Benutzer. Benutzer mit Einmalcode und der System-Administrator gehen nicht.

## Entitäten

| Entität | |
| --- | --- |
| **Kontostand** je Konto | mit Langzeitstatistik; Konten, die auf dem Dashboard der App ausgeblendet sind, sind zunächst deaktiviert, archivierte fehlen |
| **Letzter Abruf** je Konto (Diagnose) | Zeitpunkt des letzten erfolgreichen Bankabrufs, nur bei Konten mit Bankverbindung |
| **Gesamtsaldo** | wie auf dem Dashboard der App |
| **Veränderung seit Monatsbeginn** | des Gesamtsaldos |
| **Einnahmen im Monat**, **Ausgaben im Monat** | ohne Umbuchungen, mit Langzeitstatistik |
| **Ausgabenprognose** | für den ganzen laufenden Monat |
| **Erwartete Eingänge**, **Erwartete Abbuchungen** | noch nicht gebuchte Termine bis Monatsende |
| **Nächste geplante Buchung** | Datum; Name und Betrag in den Attributen `booking` und `amount` |
| **Budget … verbleibend** je Kategorie mit Budget | negativ, wenn überschritten; Attribute `budget` und `spent` |
| **Kredit … Restschuld** je Kredit | Attribut `progress`: getilgter Anteil in Prozent |
| **Depotwert** | nur mit Depot; Attribute `gain` und `cash` |
| Binärsensor **Bankabruf** | an, wenn ein Abruf fehlschlug oder auf eine TAN wartet; Text im Attribut `messages` |

Neue Konten, Budgets und Kredite erscheinen von selbst, gelöschte verschwinden. Abgefragt wird alle 10 Minuten, bei Bedarf sofort mit der Aktion `homeassistant.update_entity` auf eine der Entitäten.

## Beispiele

Push bei niedrigem Kontostand. Die Bedingung verhindert, dass die Nachricht nach jedem Neustart noch einmal kommt:

```yaml
triggers:
  - trigger: numeric_state
    entity_id: sensor.ha_finance_kontostand_girokonto
    below: 200
conditions:
  - condition: template
    value_template: >
      {{ trigger.platform == 'numeric_state'
         and trigger.from_state is not none
         and is_number(trigger.from_state.state) }}
actions:
  - action: notify.send_message
    target:
      entity_id: notify.mein_handy
    data:
      message: "Girokonto: nur noch {{ trigger.to_state.state }} €"
```

Push, wenn der Bankabruf eine TAN braucht oder fehlschlägt:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.ha_finance_bankabruf
    from: "off"
    to: "on"
actions:
  - action: notify.send_message
    target:
      entity_id: notify.mein_handy
    data:
      message: "{{ state_attr('binary_sensor.ha_finance_bankabruf', 'messages') | join(', ') }}"
```

## Datenschutz

- **Alle Benutzer von Home Assistant können die Werte sehen**, auch ohne Administratorrechte. Einzelne Entitäten lassen sich deaktivieren.
- Home Assistant speichert die Werte im Verlauf und in der Langzeitstatistik, also auch in Backups. Adresse, Benutzername und Passwort liegen im Ordner `.storage`.
- Die Integration spricht nur mit der eingetragenen Adresse. Eine Adresse außerhalb des eigenen Netzes sollte mit `https://` beginnen.

## Entwicklung

```bash
python3.14 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest
ruff check . && ruff format --check .
```

`FINANCE_URL=http://localhost:8099 pytest -k real` prüft zusätzlich gegen eine laufende App, mit Anmeldung über `FINANCE_USERNAME` und `FINANCE_PASSWORD`.
