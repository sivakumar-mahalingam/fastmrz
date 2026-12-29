# Changelog

All notable changes to FastMRZ will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Added

- A `fastmrz` command, also run as `python -m fastmrz`: reads images and PDFs (several in parallel, or one from
  standard input) and prints the fields as JSON or the MRZ text, saves the portrait and the MRZ strip, validates and
  builds MRZs. The exit code says whether every document was read with `status: SUCCESS`. See
  [Command Line](cli.md) (#82)

### Changed

- The README shows the MRZ reading animation again, in a short "How it works" section. The documentation images
  moved from `docs/` to `docs/assets/` (#78)

### Removed

- The `test` console script. Installing FastMRZ created a global `test` command that only started Python's test
  runner, with a name that can shadow the shell's `test` command. Run the tests with
  `python -m unittest tests.test_fastmrz` from a clone of the repository, as before (#82)

### Fixed

- Empty input (`b""` as `bytes` or `base64`, or an empty image file) raised `cv2.error` instead of
  `ValueError("Input is not a valid image.")`, and stopped `get_details_batch` (#82)

### Planned

- Image enhancement model parameter
- Text image enhancement model
- Russian internal passport (2 x 44, `PNRUS`), see #94
- French driving licence (1 x 30, starts like `D1FRA`)
- Chinese permit for travel to Hong Kong and Macau (1 x 30)
- Swiss driving licence (9 + 30 + 30, `FACHE` / `FALIE`)
- Dutch driving licence (1 line, starts with `D1NLD`)
- Chinese permit for travel to Taiwan
- Chinese mainland travel permits for Hong Kong, Macau and Taiwan residents

---

## [3.2.0] - 2026-12-27

New features and no breaking API change. FastMRZ can now return the MRZ position, the holder's
portrait and a `PASS`/`FAIL` result per check digit, has a strict mode and async methods, reads the French ID card,
builds MRZs, and renders PDFs with pypdfium2 instead of PyMuPDF. See [Upgrading from 3.1](#from-31-to-32) before
updating.

### Added

- `FastMRZ.read()` returns a frozen `MRZReading` with the MRZ lines and their position in the image: one quad per
  line in text orientation (also for upside-down documents), tight quads around the characters (`None` for a line
  that cannot be measured), an estimate of the character pitch in pixels, overall and per-line recogniser
  confidence, and for PDF input the page index and rendered image size. `to_dict()` gives a JSON-serialisable
  form (#47, #48)
- `strict` keyword argument on `get_details`, `get_details_batch`, `read`, `get_mrz_image` and `get_face_image`
  (default `False`). With `strict=True` the MRZ is returned as read: no character is changed to make a check digit
  pass and the issuing state is not aligned with the nationality, so a misread field gives `status: "FAILURE"`
  instead of a guessed value. Line length and the character type of each position are still enforced. A strict
  read that fails a check tries more detector settings before giving up, so it can take longer than a default
  read (#55)
- `*_check` keys in the `get_details` result (`document_number_check`, `birth_date_check`, `expiry_date_check`,
  `optional_data_check` for TD3, `final_check` for TD1/TD2/TD3/FRA_ID), each `"PASS"` or `"FAIL"`, so every failing
  check digit can be seen, not only the first one in `status_message`. They come after the existing keys, which are
  unchanged, and are included also with `include_checkdigit=False` (#58)
- `generate_mrz()` builds the MRZ of a TD1, TD2, TD3, MRVA or MRVB document from its fields, with every check digit
  computed. Its arguments match the keys of the `get_details` result, so the two round-trip (#59)
- `get_face_image()` returns the holder's portrait as an upright BGR crop, or `None`. The MRZ gives the document's
  orientation and scale; a bundled YuNet face detector (MIT licence, 230 KB, run with OpenCV) finds the face, which
  must be where ICAO 9303 places the portrait: above the MRZ on the left for TD2, TD3, MRV-A, MRV-B and the French ID
  card. On TD1 cards the portrait is on the other side, so it is found only when both sides are in the image. Works
  for rotated and upside-down documents and for every image input type, including PDF. The face detector is loaded
  on first use (#60)
- French national identity card (1995-2021) as `mrz_type: "FRA_ID"`: a 2 x 36 MRZ with a national, non-ICAO layout
  that was read as TD2 and failed. Its check digits are validated and used by the repair step; the result has the
  TD2 keys (`nationality_code`, `expiry_date` and `optional_data` are `""`) plus `issue_date` and
  `administrative_code`. National layouts are added as entries in the parser's format tables (#61)
- Async methods `get_details_async`, `get_details_batch_async`, `read_async`, `get_mrz_image_async` and
  `get_face_image_async` for async web services (FastAPI, aiohttp). Each runs the synchronous method in the event
  loop's default thread pool, so the loop is not blocked during a read; arguments, results and exceptions are the
  same. No new dependency (#60, #62)
- Documentation on Read the Docs at https://fastmrz.readthedocs.io/, linked from the README badge and the
  `Documentation` project URL on PyPI, with a new Usage Guide and FAQ (#75)

### Changed

- **PDF pages are rendered with pypdfium2 instead of PyMuPDF.** pypdfium2 (Google's PDFium, BSD-3-Clause /
  Apache-2.0) replaces PyMuPDF (AGPL-3.0), so PDF support has no copyleft licence and stays part of the default
  install: `pip install fastmrz` is enough for `input_type="pdf"`. The `pdf` extra is kept as an empty alias, so
  `pip install "fastmrz[pdf]"` keeps working. Pages, page index and rendered image size are the same as before.
  PDFium is not thread-safe, so rendering is serialised by a lock; detection and recognition stay parallel (#63, #68)
- `get_details` and `get_mrz_image` share the MRZ search with `read`. `get_mrz_image(..., input_type="text")` now
  raises a `ValueError` that says text input is not supported, instead of "Unsupported input_type"
- The README is shorter: the API tables, output fields, pipeline and FAQ moved to the documentation. The README and
  docs state that the bundled model `mrz_rec.onnx` is Apache-2.0 and was trained on synthetic data only (#63, #75)
- A **Tests** GitHub Actions workflow runs the test suite on Python 3.8-3.13 (Linux, Windows, macOS) and the strict
  documentation build on every pull request and push to `main`. Runs on `main` are no longer cancelled by the next
  push (#57, #71)

---

## [3.1.1] - 2026-11-21

### Changed

- Relicensed FastMRZ from AGPL-3.0 to Apache-2.0

---

## [3.1.0] - 2026-11-21

PDF support by default and an updated recogniser model, plus documentation and repository cleanup (#41). The public API is unchanged.

### Added

- Security policy (`.github/SECURITY.md`) with private vulnerability reporting
- Issue templates for bug reports, feature requests, improvements and blank issues, and a pull request template

### Changed

- PDF support is installed by default: `pymupdf` is now a regular dependency, so `pip install fastmrz` is enough for `input_type="pdf"`. The `pdf` extra is kept as an empty alias, so `pip install "fastmrz[pdf]"` keeps working
- Updated recogniser model (`fastmrz/model/mrz_rec.onnx`, now 2.5 MB), trained on synthetic MRZ data
- Version bumped to 3.1.0 in `pyproject.toml`, `fastmrz/__init__.py` and `uv.lock`

### Removed

- The `tools/` folder and all references to it from the README, docs, tests and `.gitignore`
- The bundled ICAO Doc 9303 PDFs (`docs/9303_p*_cons_en.pdf`); the docs link to the official [ICAO Doc 9303](https://www.icao.int/publications/pages/publication.aspx?docnum=9303) page instead

---

## [3.0.0] - 2026-11-21

Complete rewrite of the reading pipeline. The public API is unchanged.

### Removed

- **Tesseract OCR and `pytesseract` (removed in v3).** No system dependency and no `mrz.traineddata` / tessdata to install.
- The ONNX segmentation model `mrz_seg.onnx` and the `setup.py` / `MANIFEST.in` packaging files.

### Added

- Built-in 2.4 MB ONNX CTC line recogniser (`mrz_rec.onnx`), run through OpenCV
- Classical-CV MRZ detector that works at any rotation, skew and perspective
- Check-digit guided repair of misread characters
- `input_type="bytes"` for encoded image bytes
- `input_type="pdf"` (optional extra: `pip install "fastmrz[pdf]"`)
- `get_details_batch()` for parallel processing of many documents
- `get_mrz_image()` returning the rectified MRZ strip
- `model_path` argument to load a custom recogniser
- Type hints (`py.typed`) and exported `InputType`, `InputData`, `MRZDetails` types
- `"Invalid date of birth"` / `"Invalid date of expiry"` status messages

### Changed

- `tesseract_path` and `tessdata_path` are deprecated and ignored (Tesseract removed in v3); passing them raises a `FutureWarning`
- Dependencies are now `numpy` and `opencv-python-headless>=4.8`

### Fixed

- Lines dropped or MRZ not found (e.g. Chinese passports whose line 2 has no `<`)
- Rotated or skewed images not read
- `<` as an empty optional-data check digit reported as invalid
- TD1 optional data read from the wrong place; long TD1 document numbers not joined
- Crashes on a missing given name or invalid dates

---

## [2.1] - 2024

### Added

- `status_message` field in output for detailed error reporting
- `validate_mrz()` method for standalone MRZ validation
- `include_checkdigit` parameter to control check digit inclusion in output
- Support for MRVA (Machine-Readable Visa Type A) documents
- Support for MRVB (Machine-Readable Visa Type B) documents
- NumPy array input support (`input_type="numpy"`)
- Base64 string input support (`input_type="base64"`)
- Raw MRZ text input support (`input_type="text"`)

### Changed

- Renamed `message` to `status_message` in output dictionary
- Updated ONNX segmentation model
- Improved MRZ text cleansing logic

### Fixed

- MRZ detection for skewed document images
- Check digit validation for TD1 documents

---

## [2.0] - 2024

### Added

- Custom ONNX segmentation model for MRZ detection
- Contour-based ROI extraction
- Support for TD1, TD2, and TD3 document types
- ICAO 9303 checksum validation
- Date formatting (YYMMDD to ISO 8601)
- Century resolution for birth dates
- JSON output format
- Custom trained data (`mrz.traineddata`) for the OCR engine (Tesseract, removed in v3)

### Changed

- Complete rewrite of the extraction pipeline
- Replaced traditional image processing with ML-based segmentation
- Improved accuracy for challenging document images

---

## [1.0] - Initial Release

### Added

- Basic MRZ extraction from passport images
- Tesseract OCR integration (removed in v3)
- Contour detection for MRZ region identification
- Support for TD3 (passport) documents
- JSON output format

---

## Version Summary

| Version | Release Date | Key Features |
|---------|--------------|--------------|
| 3.2.0 | 2026-12-27 | `read`, `get_face_image`, strict mode, per-check results, async methods, `generate_mrz`, French ID card, pypdfium2 |
| 3.1.1 | 2026-11-21 | Relicensed from AGPL-3.0 to Apache-2.0 |
| 3.1.0 | 2026-11-21 | PDF support by default, updated recogniser model, security policy, issue and PR templates |
| 3.0.0 | 2026-11-21 | Tesseract removed, built-in ONNX recogniser, PDF and batch input |
| 2.1 | 2024 | MRVA/MRVB support, validation, multiple input formats |
| 2.0 | 2024 | ONNX model, complete pipeline rewrite |
| 1.0 | - | Initial MRZ extraction |

---

## Migration Guide

### From 3.1 to 3.2

The API is unchanged and every new argument is optional. Check these points:

1. **New keys in `get_details` results:** `document_number_check`, `birth_date_check`, `expiry_date_check`,
   `optional_data_check` and `final_check` are added after the existing keys. Code that compares the whole result
   dict, or expects an exact set of keys, needs updating.
2. **New `mrz_type` `"FRA_ID"`:** French ID cards issued 1995-2021 were returned as a failing `TD2`; they are now
   `FRA_ID` with `SUCCESS` when valid. Code that branches on `mrz_type` should handle it.
3. **PyMuPDF is no longer installed:** PDF rendering uses pypdfium2. If your own code imports `pymupdf` or `fitz`
   and relied on FastMRZ installing it, add it to your own dependencies.
4. **`get_mrz_image(..., input_type="text")`** raises a `ValueError` with a clearer message; it raised a
   `ValueError` before too.

### From 2.x to 3.0

Version 3.0 keeps the 2.x API, so existing code runs unchanged:

1. **Nothing extra to install:** Tesseract and `mrz.traineddata` are no longer used (removed in v3).

2. **Constructor arguments:** `tesseract_path` and `tessdata_path` are ignored (Tesseract removed in v3) and raise a `FutureWarning`. Remove them:
   ```python
   fast_mrz = FastMRZ()
   ```

3. **Output:** the same keys and `status` / `status_message` values. Invalid dates are now reported (`"Invalid date of birth"`, `"Invalid date of expiry"`) and returned as the raw `YYMMDD`.

4. **PDF input:** works with a plain `pip install fastmrz` (rendered with pypdfium2; PyMuPDF is no longer used).

### From 1.x to 2.x

Version 2.0 introduced significant changes:

1. **ONNX Model**: The extraction pipeline now uses an ONNX segmentation model. In 2.x, the `mrz.traineddata` file also had to be installed (no longer needed: removed in v3).

2. **Output Format**: The output dictionary structure may have changed. Check the [API Reference](api-reference.md) for the current format.

3. **OCR engine path**: In 2.x, if the OCR engine was not in your PATH, you had to pass `tesseract_path` explicitly. This argument is ignored since Tesseract was removed in v3.

### From 2.0 to 2.1

Version 2.1 is backward compatible with 2.0. New features are additive:

- `validate_mrz()` method is new
- `include_checkdigit` parameter is new (defaults to `True` for compatibility)
- `status_message` replaces `message` in output

---

## Release Process

Steps for a maintainer to publish the [Unreleased] changes:

1. Set the version (for example `3.2.0`) in `pyproject.toml` and `fastmrz/__init__.py`, then run `uv lock`.
2. In this file, rename `## [Unreleased]` to `## [3.2.0] - YYYY-MM-DD`, add an empty `## [Unreleased]` above it,
   and set the date in the Version Summary table.
3. Merge to `main`, tag `v3.2.0`, and create the GitHub release with this section as its notes.
4. Build and upload: `uv build`, then `uv publish` (or `twine upload dist/*`).
5. Read the Docs builds `stable` from the new tag.

Releases are published to PyPI. To install a specific version:

```bash
pip install fastmrz==3.2.0
```

---

## Links

- [PyPI Releases](https://pypi.org/project/fastmrz/#history)
- [GitHub Releases](https://github.com/sivakumar-mahalingam/fastmrz/releases)
- [Issue Tracker](https://github.com/sivakumar-mahalingam/fastmrz/issues)
