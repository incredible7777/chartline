# Chartline

Chartline converts vector aerodrome charts into downloadable airport JSON and a clickable, north-up map. All airport data comes from the PDF. The app needs no API key, external airport database, or map tiles.

![Delhi airport map showing runway, taxiway and hotspot layers](docs/chartline.png)

The app opens with two example results. In a hosted installation, the selected PDF goes to the server for extraction. The application does not keep a copy. Run locally to keep a PDF on your own machine.

## Explore the results

Open [Chartline-Offline.html](Submission/Chartline-Offline.html) in a browser after downloading the file or extracting the archive. Choose Delhi or Baku, search for a feature such as `HS1`, and click its name to see the position. The offline viewer contains both saved results and the walkthrough. To process a new chart, run the Python app below.

- [Captioned walkthrough](Submission/Chartline-Demo.mp4) · [Transcript with timestamps](Submission/Chartline-Demo.srt)
- [PowerPoint overview](Submission/Chartline.pptx) · [Desktop and mobile screenshots](Submission/screenshots/)
- [Baku JSON](examples/UBBB.json) · [Delhi JSON](examples/VIDP.json)

## Run locally

Tested with 64-bit Python 3.12 on Windows. In PowerShell, from the project directory, run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On Linux or macOS, create a virtual environment with `python3.12 -m venv .venv` and use `.venv/bin/python` in the last two commands. Open [Chartline](http://127.0.0.1:8765). Choose a sample, click **Upload PDF** or drop a chart onto the page. Drag to pan, scroll to zoom, toggle layers, and select a feature to inspect its coordinates. **Review extraction** shows alignment errors and omissions. **JSON** previews the data. **Download JSON** saves it. An unsuccessful upload leaves the previous result on screen.

## Reproduce the results

Place the two original PDFs in a folder named `Kumud-IFOA` beside the source files. The Git repository excludes the source PDFs. The assignment archive includes them. With the virtual environment active, run

```text
python extract.py Kumud-IFOA/UBBB-ADC.pdf Kumud-IFOA/VIDP-ADC.pdf -o examples
python -m unittest discover -s tests -v
```

The CLI accepts arbitrary PDF filenames. It writes one file per airport code to the output directory. The server also accepts multipart uploads to `POST /api/extract` under the field `file`. Samples are static previews. The upload handler runs the extractor from scratch, regardless of filename. Without the input PDFs, two tests skip and the other seven run against saved examples and synthetic inputs.

## Run in a container

```text
docker build -t chartline .
docker run --rm -p 8080:8080 chartline
```

Open http://localhost:8080. The container runs as an unprivileged user. Set `PORT` to override the listening port. The health endpoint is `GET /health`. Keep the service behind appropriate request limits for public use. It accepts one extraction at a time and returns HTTP 429 when busy.

## How it works

1. PyMuPDF reads text spans, paths, layer names and tables. The table reader locates ruled rows and uses native coordinate text when available. For outlined lettering, it renders cells and compares individual glyphs against local PDF and OpenCV fonts.
2. White stripe groups locate landing thresholds, including displaced thresholds. The matcher pairs reciprocal designators, tries both directions for each strip and compares possible assignments in a local WGS84 east/north plane.
3. A least-squares similarity transform fits scale, rotation and translation independently for each page. A page is rejected when any threshold residual exceeds 25 m. These are in-sample fit residuals. They do not constitute independent survey validation.
4. The extractor matches taxiway labels to yellow vector centrelines, follows near-collinear continuations, matches red circles to hotspot labels, and finds building and stand labels and light symbols. The browser plots the returned coordinates on a local metric grid.
5. Coordinates use `[latitude, longitude]` in decimal degrees. Page positions use `[x, y]` in PDF points from the top left. Each taxiway name maps to an array of polylines. A multi-page chart adds `pageNumber` to features and a parallel `taxiwayPages` array for each taxiway. The extra `review` field records warnings and errors by page.

## Verification and limitations

| Input | Runways | Thresholds | Largest fit residual | Hotspot circles |
| --- | ---: | ---: | ---: | ---: |
| UBBB | 2 | 4 | 7.68 m | 9 |
| VIDP | 4 | 8 | 6.17 m | 16 |

The regression tests check printed threshold coordinates, magnetic headings, displacements, runway dimensions, hotspot IDs, coordinate ranges, multi-page processing and unsupported pages. The two sample PDFs are aerodrome charts. Neither is a separate detailed parking chart.

- Best suited to vector charts with ruled threshold tables, decimal seconds, identifiable runway stripes, and named drawing layers. Scanned pages, other table layouts and many single-runway charts cannot currently be aligned. The web upload limit is 25 MB and 12 pages.
- Coverage is partial. Some paths, turns and taxiway labels cannot be associated reliably. Small or touching characters can be misread. Stand coordinates are label positions. Apron assignments use nearby printed captions, with uncertain values left null. An isolated stand may be identified by its drawing layer.
- Building centres use a matching footprint when available, otherwise a label position. Some leader lines and component shapes remain ambiguous. Lights are inferred from drawing symbols and layer names. Missing, repeated or grouped symbols are possible. A warning identifies undetected light classes.
- Runway length uses a matching printed dimension or threshold separation plus chart displacements when directional dimensions differ. Width is taken from compatible dimension text. A runway end without a listed displacement is treated as undisplaced on these charts.
- The 40 m taxiway and stand checks and 60 m building check have not been independently verified for every item. Review the output against the original chart. Use only for software evaluation. Never use the output for flight operations or navigation.
