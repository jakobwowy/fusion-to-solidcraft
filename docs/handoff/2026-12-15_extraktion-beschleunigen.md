# Übergabe: Fusion-Extraktion beschleunigen

Stand 15.12.2026, Fork `e71e5c7`, Extraktor Schema 30. Für eine neue Sitzung, die den Extraktor
(`fusion/ExtractTimeline/ExtractTimeline.py`) schneller und robuster machen soll.

## Ziel

Die Extraktion eines Projekts (heute MFT-CNC, 54 Designs) soll in einem Durchlauf ohne Hänger und
deutlich schneller laufen. Die Ausgabe (Timeline-JSON, Zwischenstände als STEP) darf sich dabei
inhaltlich nicht ändern. Prüfen lässt sich das mit dem Korpus: Konverterlauf vorher/nachher,
`tests/corpus/regress.py diff` muss gleich bleiben.

## Messdaten vom 15.12.

| Lauf | Designs | Schritte | Dauer |
|---|---|---|---|
| Stapel 1, Einzelteile | 34 | 836 | 6 min 7 s |
| Stapel 2, kleine Baugruppen | 12 | 625 | 5 min 22 s |

Die Timelines schreiben je Schritt Zeiten mit (`t`: `step`, `bodies`, `measure`, `places`; bei
Zwischenständen `state_step.t`). Summe über die 45 neuen Designs:

| Anteil | Sekunden |
|---|---|
| Schritt zurückrollen und messen (`step`) | 218 |
| davon Körper lesen (`bodies`) | 24 |
| Zwischenstände schreiben (`export`, `state_write`) | 24 |
| Lageerfassung (`places`, neu in Schema 30) | 0 |

Gesamtdauer etwa 690 s. Gut zwei Drittel stecken also nicht im Messen pro Schritt, sondern im Öffnen
und Schließen der Dokumente und im Auslesen der Feature-Eingaben mit zurückgerollter Timeline
(`describe_feature`, `feature_extra`). Das ist noch nicht gemessen, als Erstes messen.

Langsamste Designs (Schrittzeit): MFT-CNC-TopControlBox 50 s bei 174 Schritten,
CNC-SpindleControlUnit 21 s, MFT-CNC-X-Belt-Tensioner 19 s, MFT-CNC_CNC-Steuerung 18 s.

## Beobachtete Probleme

- **Große Baugruppen blockieren:** MFT-CNC_Table hing beim Öffnen mehr als 15 Minuten bei 4 %
  (lädt alle verknüpften Designs). Nur ein Neustart von Fusion half. Zurückgestellt sind
  MFT-CNC_Table, MFT-CNC_Assembly, MFT-CNC-Old, MFT-CNC, MFT-CNC_Absaugung, MFT-CNC_Z-Axis, OpenLift
  (`cad-projects/fusion-migration-test/work/_mftcnc_spaeter.txt`).
- **Statusdatei:** `extract/status.txt` wurde in Stapel 2 nicht fortgeschrieben, obwohl der Lauf in
  Fusion voranging (4 von 13). Hänger-Erkennung von außen ist damit unzuverlässig.
- **MCP-Aufruf:** `scripts/fusion_archive/mcp_client.py` bricht nach seinem HTTP-Timeout ab, das
  Skript in Fusion läuft weiter. Fertig ist ein Lauf erst, wenn `extract/last-message.txt` neuer ist
  als eine vorher angelegte Markerdatei.
- **Zweiter Durchgang:** Zwischenstände (`STATE_WANTED`) für nicht übersetzbare Schritte kommen erst
  in einem zweiten Lauf, nach dem Konverter. Das öffnet jedes Design noch einmal.

## Ansätze, nach erwartetem Gewinn

1. Zeit pro Design aufschlüsseln: Öffnen, Feature-Eingaben, Schrittmessung, Schließen. Dann erst
   optimieren.
2. Baugruppen mit verzögert geladenen Verweisen öffnen oder verknüpfte Designs nicht vollständig
   laden; Zeitlimit pro Dokument im Extraktor, das ein Design als „zu groß“ markiert und weitergeht.
3. Feature-Eingaben (`inputs` mit zurückgerollter Timeline) mit der Schrittmessung zusammenlegen,
   damit jede Position der Timeline nur einmal angefahren wird.
4. Zwischenstände im ersten Durchgang mitnehmen, wo absehbar ist, dass ein Schritt nicht übersetzt
   wird (Feature-Arten ohne Handler, bekannte Kernel-Grenzen), statt einen zweiten Durchgang zu
   brauchen.
5. Hänger-Erkennung und Fortschritt im Extraktor selbst (Herzschlag in eine Datei je Design).

## Wichtige Dateien und Abläufe

- Extraktor: `fusion/ExtractTimeline/ExtractTimeline.py`. Installiert unter
  `~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/Scripts/ExtractTimeline/`; die
  installierte Fassung unterscheidet sich nur in der Konfiguration oben (OUT_DIR, STATE_WANTED,
  SELECT="list", SELECT_LIST, USE_INVENTORY=False).
- Starten über das Fusion-MCP (Server `127.0.0.1:27182/mcp`): Aufruf `fusion_mcp_execute` mit einem
  Skript, das die installierte Datei mit `QUIET=True` ausführt (Beispiel in der Sitzung vom
  15.12., `extract_args.json`).
- Korpus: `cad-projects/fusion-migration-test` (Extract unter `extract/`, Referenzlauf unter `ref/`,
  Auswahllisten unter `work/`). Konverterlauf: `python3 tests/corpus/regress.py run <extract> <out>`,
  Vergleich `regress.py diff <ref> <out> --names`.
- `still_current()` entscheidet, welche Designs bei einem neuen Schema erneut gelesen werden.

## Abstimmung

Eine zweite Sitzung („Fusion-Designs sinnvoll strukturieren“) nutzt die MFT-CNC-Extracts mit. Fusion
darf immer nur eine Sitzung ansteuern; vor einem Lauf dort Bescheid geben.
