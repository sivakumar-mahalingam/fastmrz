# FAQ

---

## How do I read a passport MRZ in Python?

Install FastMRZ with `pip install fastmrz`, create a `FastMRZ` instance and pass the passport image to
`get_details`:

```python
from fastmrz import FastMRZ

fast_mrz = FastMRZ()
details = fast_mrz.get_details("passport.jpg")
```

The result contains the parsed identity fields, dates, document number, check digits and validation status. See the
[Usage Guide](usage.md).

## Which documents are supported?

Passports (TD3), ID cards (TD1, TD2), visas (MRV-A, MRV-B) and the French national ID card issued 1995-2021. See
[Supported Documents](supported-documents.md).

## Can FastMRZ be used for KYC and AML identity verification?

Yes, as the MRZ part of it. FastMRZ extracts, parses and validates the MRZ (ICAO 9303) and can crop the holder's
portrait for a face match. It is not a complete identity-proofing or compliance platform: document authenticity
checks, face matching, liveness and sanctions screening must be handled separately.

## Does a `SUCCESS` result mean the document is genuine?

No. `SUCCESS` means the MRZ has a valid format and every check digit matches. A forged document with a correctly
computed MRZ also gives `SUCCESS`, and so does an expired document. Use `strict=True` if a misread must never be
repaired into a valid-looking value.

## Does FastMRZ send images or data anywhere?

No. Everything runs locally on the CPU: the models ship inside the package and FastMRZ makes no network requests.

## Does FastMRZ support passport and ID card OCR?

Yes, for the machine-readable zone of passports, ID cards and visas, from images or PDFs. It does not read the
visual-zone text outside the MRZ.

## Can I get the holder's photo?

Yes: `get_face_image()` returns the portrait as an upright BGR crop. See
[`get_face_image`](api-reference.md#get_face_image).

## Does FastMRZ use Tesseract?

No. FastMRZ 3.x uses a bundled ONNX recogniser and does not use or require Tesseract or `mrz.traineddata`. The
deprecated `tesseract_path` and `tessdata_path` parameters are still accepted for backward compatibility but are
ignored.

## Does it need a GPU, PyTorch or PaddleOCR?

No. The only dependencies are `numpy`, `opencv-python-headless` and `pypdfium2`. A read takes about 0.1 s on a CPU.

## Is FastMRZ a drop-in replacement for PassportEye?

It covers the same core use case, but its API is not compatible with PassportEye. Replace PassportEye calls with
`FastMRZ.get_details` as shown in the [Usage Guide](usage.md).

## How do I report a reading that is wrong?

Open an [issue](https://github.com/sivakumar-mahalingam/fastmrz/issues/new/choose) with the expected and actual
output. Do not attach a real identity document: use a specimen, a synthetic image, or a redacted copy.
