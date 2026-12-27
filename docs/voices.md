# Stimmen / Voices / Voix

Acht edge-tts-Stimmen pro Sprache. Die Nummer entspricht dem Sprecher in `03_transcripts/{buch}/speakers.json`.
Eight edge-tts voices per language. The number is the speaker index in `speakers.json`.

## Français / Französisch (`--language fr`)

| Nr. | Stimme | Typ |
|---|---|---|
| 0 | `fr-FR-HenriNeural` | m, tiefer Erzähler |
| 1 | `fr-FR-EloiseNeural` | f, Kinderstimme |
| 2 | `fr-BE-CharlineNeural` | f, jünger (Kind 2) |
| 3 | `fr-FR-RemyMultilingualNeural` | m, natürlich |
| 4 | `fr-FR-VivienneMultilingualNeural` | f, Erzählerin |
| 5 | `fr-FR-DeniseNeural` | f, warm/reif |
| 6 | `fr-BE-GerardNeural` | m, belgisch |
| 7 | `fr-CH-FabriceNeural` | m, Schweizer FR |

## Schweizerdeutsch / Swiss German (`--language ch`)

| Nr. | Stimme | Typ |
|---|---|---|
| 0 | `de-CH-JanNeural` | m, Schweizerdeutsch |
| 1 | `de-CH-LeniNeural` | f, Schweizerdeutsch |
| 2 | `de-AT-JonasNeural` | m, Österreichisch (näher an CH) |
| 3 | `de-AT-IngridNeural` | f, Österreichisch |
| 4 | `de-DE-FlorianMultilingualNeural` | m, multilingual |
| 5 | `de-DE-SeraphinaMultilingualNeural` | f, multilingual |
| 6 | `de-DE-ConradNeural` | m, Hochdeutsch |
| 7 | `de-DE-KatjaNeural` | f, Hochdeutsch |

## Schweizerdeutsch über Suisse Speech (`--language chs`, kostenpflichtig)

Echter Dialekt (Standard: Baseldeutsch), braucht `SUISSE_SPEECH_KEY` in `.env`. Stimmen, Dialekt und Vortragsstil stehen in
`suisse_speech.py`. Hörprobe aller Stimmen: `python suisse_speech.py ZIELORDNER`

| Nr. | Stimme |
|---|---|
| 0 | `vera` |
| 1 | `jonas` |
| 2 | `lukas` |
| 3 | `stefan` |

## Vogtländisch / Vogtlandish (`--language vo`)

| Nr. | Stimme | Typ |
|---|---|---|
| 0 | `de-DE-FlorianMultilingualNeural` | m, multilingual (beste Dialekt-Aussprache) |
| 1 | `de-DE-SeraphinaMultilingualNeural` | f, multilingual |
| 2 | `de-DE-ConradNeural` | m |
| 3 | `de-DE-KatjaNeural` | f |
| 4 | `de-DE-KillianNeural` | m |
| 5 | `de-DE-AmalaNeural` | f |
| 6 | `de-CH-JanNeural` | m |
| 7 | `de-AT-IngridNeural` | f |

## Bairisch / Bavarian (`--language by`)

| Nr. | Stimme | Typ |
|---|---|---|
| 0 | `de-AT-JonasNeural` | m, Österreichisch (nächst an BY) |
| 1 | `de-AT-IngridNeural` | f, Österreichisch |
| 2 | `de-DE-FlorianMultilingualNeural` | m, multilingual |
| 3 | `de-DE-SeraphinaMultilingualNeural` | f, multilingual |
| 4 | `de-CH-JanNeural` | m |
| 5 | `de-CH-LeniNeural` | f |
| 6 | `de-DE-ConradNeural` | m |
| 7 | `de-DE-KatjaNeural` | f |

## Plattdeutsch / Low German (`--language nd`)

| Nr. | Stimme | Typ |
|---|---|---|
| 0 | `de-DE-FlorianMultilingualNeural` | m, multilingual (beste Dialekt-Aussprache) |
| 1 | `de-DE-SeraphinaMultilingualNeural` | f, multilingual |
| 2 | `de-DE-KillianNeural` | m |
| 3 | `de-DE-KatjaNeural` | f |
| 4 | `de-DE-ConradNeural` | m |
| 5 | `de-DE-AmalaNeural` | f |
| 6 | `de-AT-JonasNeural` | m |
| 7 | `de-CH-LeniNeural` | f |
