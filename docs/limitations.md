# Limitations

This document outlines the current limitations and known issues of FastMRZ 3.

---

## Recognition Limitations

### Known misses

Known weak spots:

- **Non-standard line length:** some documents print a 43-character line. The output is padded to the standard 44.
- **Look-alike characters without a check digit:** `0`/`O`, `0`/`D` and `O`/`Q` in names, optional data or alphanumeric document numbers depend purely on the glyph shape. Fonts far from OCR-B are less reliable there. Fields with a check digit are repaired automatically, unless `strict=True` is passed.
- **Very small print:** MRZ characters smaller than about 8 px high are not readable.

**Recommendation:** capture the document so the MRZ is reasonably sharp and its characters are at least ~10 px tall. Rotation, perspective, moderate blur, JPEG compression, dim lighting and noise are handled.

### Uncertain readings are rejected

Readings that are too uncertain are reported as `"No MRZ detected"` instead of returned. For an accepted reading, `read()` gives the recogniser confidence overall and per line; `get_details` does not include it.

### One MRZ per image

If an image contains several MRZs (e.g. a scanned page with multiple documents), only the best-scoring one is returned. For PDFs, only the first page (of up to 10) with an MRZ is used.

---

## Feature Limitations

### Face extraction finds the portrait only

`get_face_image()` crops the holder's portrait. It does not compare faces or check that the photo is genuine. On a
TD1 card the portrait is on the other side from the MRZ, so it is found only when both sides are in one image.

### MRZ generation covers ICAO formats only

`generate_mrz()` builds TD1, TD2, TD3, MRVA and MRVB. It does not build the French ID card (FRA_ID) layout.

### Text input is not auto-corrected

`input_type="text"` parses the MRZ exactly as given. The check-digit guided repair only applies to images, where the recogniser's per-character alternatives are known.

### PDF rendering

`input_type="pdf"` renders up to the first 10 pages at 200 dpi.

---

## Validation Limitations

### Checksum and format validation only

FastMRZ validates the format, dates and check digits, but does not validate:

- Country code authenticity (unknown codes lower a reading's score, but are not reported as errors)
- Document number format validity
- Document expiry status (expired documents are still parsed and reported as `SUCCESS`)

### No Cross-Field Validation

There is no validation that checks relationships between fields:

- Issuer code vs. nationality code consistency
- Document code vs. document type consistency
- Optional data format validation

### One status message

When validation fails, `status_message` names the first problem found. Use the `*_check` keys to see every failing check digit.

---

## Platform Limitations

### Operating System Support

FastMRZ is tested on:

- macOS
- Linux (POSIX)
- Windows 10/11

Other platforms (e.g., mobile, embedded systems) are not officially supported.

### Python Version

Requires Python 3.8 or higher.

### Architecture

The ONNX recogniser is run via OpenCV's DNN module, which may have different performance characteristics on different CPU architectures (x86, ARM, etc.).

---

## Security Considerations

### No Encryption

FastMRZ does not encrypt data in memory or during processing. MRZ data contains sensitive personal information.

### No Redaction

The package does not sanitize or redact MRZ data in its return values. Take care when logging results.

---

## Resolved since 2.x

These limitations of earlier versions no longer apply:

- **Tesseract dependency:** removed in v3. There is no system dependency and no `mrz.traineddata` to install.
- **Rotated or skewed images:** detection works at any rotation, skew and perspective.
- **Fixed 256x256 segmentation crop:** replaced by multi-scale line detection.
- **No PDF support:** `input_type="pdf"`.
- **No bulk processing:** `get_details_batch()`.
- **No `get_mrz_image`:** implemented.
- **No face extraction:** `get_face_image()`.
- **No confidence scores:** `read()` returns them.
- **No MRZ generation:** `generate_mrz()`.
- **Only the first failing check reported:** the `*_check` keys report every check digit.
- **Valid MRZs reported as invalid:** check rules now follow ICAO 9303 (e.g. `<` as an empty optional-data check digit).

---

## Planned Improvements

- [ ] Image enhancement model parameter
- [ ] Text image enhancement model
- [ ] Russian internal passport (2 x 44, `PNRUS`), see [#94](https://github.com/sivakumar-mahalingam/fastmrz/issues/94)
- [ ] French driving licence (1 x 30, starts like `D1FRA`)
- [ ] Chinese permit for travel to Hong Kong and Macau (1 x 30)
- [ ] Swiss driving licence (9 + 30 + 30, `FACHE` / `FALIE`)
- [ ] Dutch driving licence (1 line, starts with `D1NLD`)
- [ ] Chinese permit for travel to Taiwan
- [ ] Chinese mainland travel permits for Hong Kong, Macau and Taiwan residents

---

## Reporting Issues

If you encounter issues not documented here, please:

1. Check the [Issue Tracker](https://github.com/sivakumar-mahalingam/fastmrz/issues) for existing reports
2. Open a new issue with:
   - A description of the problem
   - Sample image (if possible)
   - Expected vs. actual output
   - System information (OS, Python version, FastMRZ version)

---

## Next Steps

- Learn about [checksum validation](checksum-validation.md)
- Review the [contributing guide](contributing.md)
- Check the [changelog](changelog.md) for version history
