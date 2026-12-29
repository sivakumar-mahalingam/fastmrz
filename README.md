# FastMRZ - Python Passport MRZ Reader, Parser and Validator

<div align="center">

[![PyPI](https://img.shields.io/pypi/v/fastmrz?logo=pypi&logoColor=959DA5&color=blue)](https://pypi.org/project/fastmrz/)
![Python](https://img.shields.io/badge/python-3.8+-blue?logo=python&logoColor=959DA5)
[![Downloads](https://static.pepy.tech/badge/fastmrz)](https://pypistats.org/packages/fastmrz)
[![License](https://img.shields.io/badge/license-Apache%202.0-34D058?color=blue)](https://github.com/sivakumar-mahalingam/fastmrz/blob/main/LICENSE)
[![DeepWiki](https://img.shields.io/badge/DeepWiki-fastmrz-blue.svg)](https://deepwiki.com/sivakumar-mahalingam/fastmrz)
[![Known Vulnerabilities](https://img.shields.io/badge/Snyk_security-monitored-blue)](https://security.snyk.io/package/pip/fastmrz)
[![llms.txt](https://img.shields.io/badge/llms.txt-%E2%9C%93-blue)](https://context7.com/sivakumar-mahalingam/fastmrz/llms.txt)
[![CodeFactor](https://www.codefactor.io/repository/github/sivakumar-mahalingam/fastmrz/badge)](https://www.codefactor.io/repository/github/sivakumar-mahalingam/fastmrz)
[![Tests](https://github.com/sivakumar-mahalingam/fastmrz/actions/workflows/tests.yml/badge.svg)](https://github.com/sivakumar-mahalingam/fastmrz/actions/workflows/tests.yml)
[![CodeQL](https://github.com/sivakumar-mahalingam/fastmrz/actions/workflows/codeql.yml/badge.svg)](https://github.com/sivakumar-mahalingam/fastmrz/actions/workflows/codeql.yml)
[![Documentation](https://img.shields.io/readthedocs/fastmrz?logo=readthedocs&logoColor=959DA5)](https://fastmrz.readthedocs.io/en/latest/)

<a href="https://github.com/sivakumar-mahalingam/fastmrz/" target="_blank">
    <img src="https://raw.githubusercontent.com/sivakumar-mahalingam/fastmrz/1c71e741c59bb6e676e6a64078f992abd3c51615/docs/assets/FastMRZ.png" alt="FastMRZ Python passport MRZ reader" />
</a>

**An open-source Python MRZ scanner and OCR reader for passports, identity cards and visas.**

FastMRZ detects, reads, parses and validates machine-readable zones (MRZ) from passport, ID card and visa images,
PDFs, Base64 data and raw text. It combines OpenCV detection, a bundled ONNX recognition model and ICAO 9303
check-digit validation for KYC, AML, onboarding and identity verification workflows. It does not use or require
Tesseract, PaddleOCR, PyTorch or a GPU.

[Quick start](#quick-start) •
[Features](#features) •
[How it works](#how-it-works) •
[Installation](#installation) •
[Usage](#usage) •
[Documentation](https://fastmrz.readthedocs.io/en/latest/) •
[Contributing](#contributing)

</div>

## Quick start

```bash
pip install fastmrz
```

```python
from fastmrz import FastMRZ

fast_mrz = FastMRZ()
details = fast_mrz.get_details("data/td3.jpg")
```

```python
{
    "mrz_type": "TD3",
    "document_code": "P",
    "issuer_code": "UTO",
    "document_number": "L898902C3",
    "surname": "ERIKSSON",
    "given_name": "ANNA MARIA",
    "nationality_code": "UTO",
    "birth_date": "1974-08-12",
    "sex": "F",
    "expiry_date": "2012-04-15",
    "optional_data": "ZE184226B",
    "mrz_text": "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10",
    "status": "SUCCESS",
    # ... plus each check digit and its PASS/FAIL result
}
```

All keys are described in the [output format](https://fastmrz.readthedocs.io/en/latest/api-reference/#output-format).

## Features

- **Any angle:** OpenCV finds the MRZ at any rotation, skew or perspective, also small documents in a larger photo.
- **Built-in recogniser:** a 2.5 MB ONNX model, trained on synthetic data only, runs through OpenCV. No OCR engine,
  GPU or cloud service.
- **ICAO 9303 validation:** every check digit is verified, and misread characters are repaired with the check
  digits. `strict=True` turns repair off.
- **All standard formats:** TD1, TD2, TD3 (passports), MRV-A and MRV-B (visas), plus the French ID card (1995-2021).
- **Any input:** image path, NumPy array, Base64, image bytes, PDF, or MRZ text.
- **More than text:** MRZ position and confidence (`read`), the MRZ strip (`get_mrz_image`) and the holder's portrait
  (`get_face_image`).
- **Built for services:** batch processing, async methods for FastAPI and aiohttp, thread-safe, fully typed.
- **Test data:** `generate_mrz` builds a valid MRZ from fields.
- **Command line:** `fastmrz passport.jpg` prints the fields as JSON, no Python code needed.

FastMRZ is the MRZ layer for KYC, AML, customer onboarding and border control systems. It runs locally and sends no
data anywhere.

## How it works

FastMRZ finds the MRZ on the document, reads its lines with the built-in recogniser, checks every check digit,
and splits the text into fields:

![FastMRZ reading a passport MRZ and splitting it into fields](https://raw.githubusercontent.com/sivakumar-mahalingam/fastmrz/1c71e741c59bb6e676e6a64078f992abd3c51615/docs/assets/mrz.gif)

See [how it works](https://fastmrz.readthedocs.io/en/latest/how-it-works/) for the full pipeline.

## Installation

```bash
pip install fastmrz
```

Python 3.8 or newer. The dependencies (`numpy`, `opencv-python-headless`, `pypdfium2`) are installed automatically;
no system packages are needed. See the [installation guide](https://fastmrz.readthedocs.io/en/latest/getting-started/)
for the supported versions.

> **Upgrading from 2.x:** the public API is unchanged, and Tesseract is no longer needed. See the
> [migration guide](https://fastmrz.readthedocs.io/en/latest/changelog/#migration-guide).

## Usage

```python
from fastmrz import FastMRZ, generate_mrz

fast_mrz = FastMRZ()   # loads the model once; share it across threads

details = fast_mrz.get_details("scan.pdf", input_type="pdf")         # also numpy, base64, bytes, text
text = fast_mrz.get_details("data/td3.jpg", ignore_parse=True)        # MRZ text only
results = fast_mrz.get_details_batch(["a.jpg", "b.jpg", "c.jpg"])     # in parallel, in input order
details = await fast_mrz.get_details_async(image_bytes, input_type="bytes")   # in async code (FastAPI, aiohttp)

reading = fast_mrz.read("data/td3.jpg")             # MRZ position, character size, confidence
face = fast_mrz.get_face_image("data/td3.jpg")      # holder's portrait, upright BGR crop
fast_mrz.validate_mrz(text)                         # {"is_valid": True, ...}
```

Check `details["status"]` before using the fields: it is `SUCCESS` only when the format and every check digit are
valid. The [usage guide](https://fastmrz.readthedocs.io/en/latest/usage/) covers each task with examples.

From the shell:

```bash
fastmrz passport.jpg                         # fields as JSON; exit code 0 when status is SUCCESS
fastmrz scans/*.pdf --text                   # MRZ text of many files
fastmrz validate "P<UTO..." "L898902C3..."   # check an MRZ string
```

See the [command line guide](https://fastmrz.readthedocs.io/en/latest/cli/) for every option.

## Documentation

The full documentation is at [fastmrz.readthedocs.io](https://fastmrz.readthedocs.io/en/latest/):

- [Usage guide](https://fastmrz.readthedocs.io/en/latest/usage/): common tasks, one example each
- [Command line](https://fastmrz.readthedocs.io/en/latest/cli/): the `fastmrz` command
- [API reference](https://fastmrz.readthedocs.io/en/latest/api-reference/): every method, argument and output key
- [Supported documents](https://fastmrz.readthedocs.io/en/latest/supported-documents/): MRZ formats and fields
- [How it works](https://fastmrz.readthedocs.io/en/latest/how-it-works/): the processing pipeline
- [FAQ](https://fastmrz.readthedocs.io/en/latest/faq/) and [limitations](https://fastmrz.readthedocs.io/en/latest/limitations/)
- [Changelog](https://fastmrz.readthedocs.io/en/latest/changelog/): version history and upgrade notes

## Contributing

Contributions are welcome. Read the [contributing guide](https://fastmrz.readthedocs.io/en/latest/contributing/),
then:

```bash
git clone https://github.com/<your-username>/fastmrz.git
cd fastmrz
pip install -e .
python -m unittest tests.test_fastmrz
```

Open an [issue](https://github.com/sivakumar-mahalingam/fastmrz/issues/new/choose) to report a bug or propose an
improvement. Please do not attach real identity documents; use synthetic or redacted samples.

If your organization uses FastMRZ, share your use case in an issue titled `We are using FastMRZ!`.

## Security

Report vulnerabilities privately as described in the [security policy](https://github.com/sivakumar-mahalingam/fastmrz/blob/main/.github/SECURITY.md). Do not open public issues
for security problems.

## License

FastMRZ is licensed under the [Apache License 2.0](https://github.com/sivakumar-mahalingam/fastmrz/blob/main/LICENSE). This includes the bundled recogniser model
(`fastmrz/model/mrz_rec.onnx`), which was trained on synthetic MRZ data only, with no real identity documents.

The bundled face detection model (`fastmrz/model/face_detection_yunet_2023mar.onnx`, YuNet from the
[OpenCV Model Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)) is MIT licensed; see
[`fastmrz/model/LICENSE-face_detection_yunet.txt`](https://github.com/sivakumar-mahalingam/fastmrz/blob/main/fastmrz/model/LICENSE-face_detection_yunet.txt).

PDF pages are rendered with [pypdfium2](https://pypi.org/project/pypdfium2/), licensed BSD-3-Clause / Apache-2.0.
