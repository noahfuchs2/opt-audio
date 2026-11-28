# opt-audio

**Audio-Qualitäts-Optimierer, Binauraler 3D-Spatializer & `yt-dlp`-Begleiter – speziell abgestimmt auf die Sony WH-ULT900N (ULT WEAR) Kopfhörer.**

Läuft **komplett auf einem normalen Laptop (100 % CPU, keine GPU nötig)** und bringt eine lokale Studio-Web-Oberfläche sowie ein CLI-Tool mit.

---

## Was macht `opt-audio`?

1. **Echte Sony WH-ULT900N (ULT WEAR) Kalibrierung (AutoEq / oratory1990)**
   - Der WH-ULT900N hat ab Werk einen sehr starken Mid-Bass-Buckel (~100 Hz) und leicht zurückgenommene obere Mitten/Höhen.
   - `opt-audio` enthält 4 verifizierte 10-Band-Parametric-EQ-Messprofile (*oratory1990 Harman Target*, *AutoEq Kuulokenurkka*, *AutoEq Rtings*, *Kuulokenurkka Passiv/Kabel*), implementiert als präzise 64-Bit-RBJ-Biquad-Filter.
   - Mit dem **Korrektur-Stärke-Regler (0–120 %)** und persönlichen Geschmacksreglern (*Sub-Bass, Bass-Wärme, Stimmen-Klarheit, Höhen/Air*) behältst du genau so viel Sony-Punch, wie du magst.

2. **Binaurales 3D-Audio für geschlossene Kopfhörer**
   - **Linkwitz-Riley Bass-Crossover (<120 Hz)**: Hält den Tiefbass sauber zentriert & druckvoll.
   - **Mid/Side Stereo-Bühne**: Öffnet Instrumente im Raum ohne den Gesang auszudünnen.
   - **HRTF Head-Shadow Crossfeed (ITD + ILD)**: Simuliert natürliche Lautsprecher-Wahrnehmung *vor dem Kopf* statt „im Kopf“.
   - **Binaurale 3D-Erstreflexionen**: Asymmetrische virtuelle Raum-Frühreflexionen (FFT-Faltung) für echte 3D-Tiefe ohne matschigen Hall.

3. **MP3- & YouTube-Qualitäts-Restauration**
   - **De-Clipping**: Rekonstruiert hart geclippte Peaks (sehr häufig bei YouTube-Rips & Loudness-War-MP3s).
   - **Anti-Aliased Harmonic Air-Exciter**: Frischt fehlende Höhen oberhalb von 11,5 kHz dezent auf (2× Oversampling, keine harschen Aliasing-Artefakte).
   - **EBU R128 / ITU-R BS.1770-4 Loudness-Normalisierung + 4× True-Peak Limiter**: Einheitliche Lautstärke (Standard `-14 LUFS`, `-1.0 dBTP`) für die gesamte Bibliothek ohne Bluetooth/DAC-Übersteuerung.

4. **Verlustfreier `yt-dlp`-Workflow (statt MP3-Transcoding)**
   - Statt `yt-dlp -x --audio-format mp3` (was YouTubes Opus/AAC verlustbehaftet neu in MP3 umwandelt), lädt `opt-audio` direkt den **besten nativen Audio-Stream (Opus / M4A)** inklusive Cover & Metadaten und optimiert ihn direkt als **24-bit FLAC** oder **Opus 256k**.

5. **Lokale Studio-Web-UI + Synchronisierter A/B-Player**
   - Dateien per Drag & Drop hochladen **oder direkt ganze Musik-Ordner auf dem PC scannen**.
   - Live-EQ-Frequenzgang-Diagramm + Vorher/Nachher-Spektrum & Messwerte (LUFS, True Peak, Clipping, Spektral-Cutoff).
   - Nahtloser **A (Original) / B (Optimiert)**-Vergleich mit optionalem Lautstärke-Abgleich.
   - Stapelverarbeitung (Batch) mit vollem Erhalt von ID3/Vorbis/MP4-Tags und Album-Covern.

---

## Schnellstart

> **Kein manuelles FFmpeg nötig:** `imageio-ffmpeg` bringt automatisch eine vollständige FFmpeg-Binary (inkl. FLAC, Opus, AAC, LAME MP3) mit!

```bash
# 1. Virtuelle Umgebung erstellen & aktivieren
python3 -m venv .venv
source .venv/bin/activate        # macOS / Linux
# .venv\Scripts\activate         # Windows PowerShell/CMD

# 2. Paket installieren
pip install -e .

# 3. Web-Studio starten (öffnet automatisch den Browser)
opt-audio serve --open
```

Danach erreichst du die Oberfläche unter **http://127.0.0.1:8765**.

---

## CLI-Nutzung (Alternative zur Web-UI)

```bash
# Alle Presets und WH-ULT900N-Profile anzeigen
opt-audio presets

# Eine einzelne MP3-Datei analysieren (LUFS, Peak, MP3-Cutoff, Clipping)
opt-audio analyze mein_song.mp3

# Einzelne Datei oder ganzen Musik-Ordner optimieren
opt-audio optimize ~/Musik/Lieblingssongs -o ~/Musik/ULT900N_Optimiert -r --preset ult900n_hifi_3d --format flac

# Direkt von YouTube verlustfrei laden & für WH-ULT900N optimieren
opt-audio download "https://www.youtube.com/watch?v=..." -o ~/Musik/YouTube --preset ult900n_hifi_3d
```

---

## Optimales Setup für deine Sony WH-ULT900N

- **ULT-Taste am Kopfhörer:** Auf **AUS** stellen (alle AutoEq-Profile sind für ULT=AUS gemessen; zusätzlichen Tiefbass lieber gezielt über den *Sub-Bass*-Regler in `opt-audio` dosieren).
- **Sony Sound Connect App:** Internen EQ auf **AUS / Flat** stellen (vermeidet doppeltes EQing).
- **Bluetooth-Codec:** Wo verfügbar **LDAC (Klangqualität priorisieren)** aktivieren – harmoniert ideal mit Export als **FLAC** oder **Opus 256 kbps**.
- **DSEE:** Kann in der Sony-App ausgeschaltet bleiben, wenn der *Air-Exciter* aktiv ist (spart Akku).

---

## Braucht man AI-Modelle / GPU (z. B. Vast.ai)?

Für **85–90 % der hörbaren Klangverbesserung** (WH-ULT900N-Kalibrierung, binaurales 3D-Audio, De-Clipping, Air-Exciter, LUFS/True-Peak, verlustfreier `yt-dlp`-Download) sind **keine AI-Modelle und keine GPU nötig** – diese DSP-Pipeline läuft auf jedem normalen Laptop in wenigen Sekunden pro Song.

Optional lässt sich die modulare Pipeline später um GPU-gestützte AI-Stufen erweitern (z. B. **Demucs Stem-Separation → echtes objektbasiertes 3D-Stem-Mixing**, bei dem Vocals, Drums, Bass & Instrumente einzeln im 3D-Raum platziert werden, oder **AudioSR** für extrem niedrige MP3-Bitraten).

---

## Quellen & Lizenzhinweise

- Kopfhörer-Korrekturdaten für den Sony WH-ULT900N (ULT WEAR) stammen aus [OPRA](https://github.com/opra-project/OPRA) / oratory1990 / AutoEq (Kuulokenurkka, Rtings), lizenziert unter [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
