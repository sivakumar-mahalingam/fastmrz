# FastMRZ

![FastMRZ](https://raw.githubusercontent.com/sivakumar-mahalingam/fastmrz/main/docs/FastMRZ.png)

**FastMRZ** is an open-source Python package that automates the extraction and validation of Machine Readable Zone (MRZ) data from travel documents and identification cards. Built with classical computer vision and a compact built-in ONNX recogniser, FastMRZ delivers accurate MRZ extraction from document images with minimal setup.

---

## Overview

In today's world, where speed is critical, sensitive document processing must be automated. Whether it's passports, visas, or ID cards, extracting MRZ data with accuracy and speed is essential for building reliable identity verification applications.

FastMRZ provides a lightweight, efficient, and easy-to-use implementation that simplifies MRZ extraction for developers building systems in FinTech, security, and identity verification.

---

## Key Features

- **MRZ Detection**: Finds the MRZ at any rotation, skew or perspective
- **Built-in ONNX Recogniser**: A 2.5 MB model run through OpenCV reads each MRZ line; no OCR engine, GPU or cloud service
- **Built-in Validation**: Every ICAO 9303 check digit is verified, with a `PASS`/`FAIL` result per check digit. Misread characters are repaired using the check digits, unless `strict=True`
- **Multiple Input Formats**: Accepts image paths, NumPy arrays, Base64 strings, encoded bytes, PDFs, or raw MRZ text
- **MRZ Position and Portrait**: `read` returns where the MRZ is and how confident the read is; `get_face_image` crops the holder's portrait
- **Batch and Async**: `get_details_batch` reads many documents in parallel; `get_details_async` and the other `_async` methods keep async web services responsive
- **MRZ Generation**: `generate_mrz` builds a valid MRZ from fields, for test data
- **Local and Typed**: Runs on the CPU with no network access; ships type hints (`py.typed`)

---

## Supported Document Types

| Type | Description | Lines | Characters per Line |
|------|-------------|-------|---------------------|
| **TD1** | ID cards, US Green Card | 3 | 30 |
| **TD2** | Older ID cards and travel documents | 2 | 36 |
| **TD3** | Passports | 2 | 44 |
| **MRVA** | Machine-readable visas Type A (full-size visas) | 2 | 44 |
| **MRVB** | Machine-readable visas Type B (e.g. Schengen) | 2 | 36 |
| **FRA_ID** | French national identity card issued 1995-2021 (national layout) | 2 | 36 |

---

## Quick Start

### Installation

```bash
pip install fastmrz
```

### Basic Usage

```python
from fastmrz import FastMRZ
import json

fast_mrz = FastMRZ()
result = fast_mrz.get_details("path/to/passport.jpg")
print(json.dumps(result, indent=4))
```

### Example Output

```json
{
    "mrz_type": "TD3",
    "document_code": "P",
    "issuer_code": "GBR",
    "document_number": "707797979",
    "surname": "PUDARSAN",
    "given_name": "HENERT",
    "document_number_checkdigit": "2",
    "nationality_code": "GBR",
    "birth_date": "1995-05-20",
    "birth_date_checkdigit": "9",
    "sex": "M",
    "expiry_date": "2017-04-22",
    "expiry_date_checkdigit": "4",
    "optional_data": "",
    "optional_data_checkdigit": "0",
    "final_checkdigit": "0",
    "mrz_text": "P<GBRPUDARSAN<<HENERT<<<<<<<<<<<<<<<<<<<<<<<\n7077979792GBR9505209M1704224<<<<<<<<<<<<<<00",
    "status": "SUCCESS",
    "document_number_check": "PASS",
    "birth_date_check": "PASS",
    "expiry_date_check": "PASS",
    "optional_data_check": "PASS",
    "final_check": "PASS"
}
```

---

## Requirements

FastMRZ is pure Python and needs Python 3.8 or newer. The only dependencies are `numpy`, `opencv-python-headless` and `pypdfium2` (PDF input), installed automatically. No system packages are needed. Tesseract OCR, required up to 2.x, was removed in v3. See the [Installation Guide](getting-started.md) for details.

---

## Documentation

| Section | Description |
|---------|-------------|
| [Getting Started](getting-started.md) | Installation, prerequisites, and setup |
| [Usage Guide](usage.md) | Common tasks, one example each |
| [Command Line](cli.md) | The `fastmrz` command |
| [How It Works](how-it-works.md) | Architecture, processing pipeline, and internals |
| [Supported Documents](supported-documents.md) | Document types and MRZ formats |
| [Input Formats](input-formats.md) | Supported input types and usage |
| [API Reference](api-reference.md) | Complete API documentation |
| [Checksum Validation](checksum-validation.md) | How ICAO check digits work |
| [Limitations](limitations.md) | Current limitations and known issues |
| [FAQ](faq.md) | Common questions |
| [Contributing](contributing.md) | How to contribute to the project |
| [Changelog](changelog.md) | Version history and release notes |

---

## Links

- **GitHub Repository**: [https://github.com/sivakumar-mahalingam/fastmrz](https://github.com/sivakumar-mahalingam/fastmrz)
- **PyPI Package**: [https://pypi.org/project/fastmrz/](https://pypi.org/project/fastmrz/)
- **Issue Tracker**: [https://github.com/sivakumar-mahalingam/fastmrz/issues](https://github.com/sivakumar-mahalingam/fastmrz/issues)

---

## License

Distributed under the Apache License 2.0. See [LICENSE](https://github.com/sivakumar-mahalingam/fastmrz/blob/main/LICENSE) for more information.
