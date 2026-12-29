# Usage Guide

Common tasks with FastMRZ, one example each. The [API reference](api-reference.md) has every argument and
return value.

---

## Create one reader

```python
from fastmrz import FastMRZ

fast_mrz = FastMRZ()
```

Creating `FastMRZ()` loads the recogniser model, so create it once and reuse it. One instance can be shared by
several threads.

---

## Read a document

```python
details = fast_mrz.get_details("data/td3.jpg")
```

```json
{
    "mrz_type": "TD3",
    "document_code": "P",
    "issuer_code": "UTO",
    "document_number": "L898902C3",
    "surname": "ERIKSSON",
    "given_name": "ANNA MARIA",
    "document_number_checkdigit": "6",
    "nationality_code": "UTO",
    "birth_date": "1974-08-12",
    "birth_date_checkdigit": "2",
    "sex": "F",
    "expiry_date": "2012-04-15",
    "expiry_date_checkdigit": "9",
    "optional_data": "ZE184226B",
    "optional_data_checkdigit": "1",
    "final_checkdigit": "0",
    "mrz_text": "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10",
    "status": "SUCCESS",
    "document_number_check": "PASS",
    "birth_date_check": "PASS",
    "expiry_date_check": "PASS",
    "optional_data_check": "PASS",
    "final_check": "PASS"
}
```

The keys depend on the document type: see [Output Format](api-reference.md#output-format).

### Other inputs

```python
details = fast_mrz.get_details(image_array, input_type="numpy")   # BGR or greyscale ndarray
details = fast_mrz.get_details(b64_string, input_type="base64")   # data: URIs allowed
details = fast_mrz.get_details(image_bytes, input_type="bytes")   # encoded JPEG, PNG, ...
details = fast_mrz.get_details("scan.pdf", input_type="pdf")      # path or bytes, up to 10 pages
details = fast_mrz.get_details(mrz_string, input_type="text")     # parse only, no OCR
```

See [Input Formats](input-formats.md) for details on each type.

### Only the MRZ text

```python
text = fast_mrz.get_details("data/td3.jpg", ignore_parse=True)
# "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10"
```

`""` when no MRZ is found.

---

## Check the result

A document is `SUCCESS` only when the format and every check digit are valid. Check `status` before using the
fields:

```python
details = fast_mrz.get_details(path)
if details["status"] == "SUCCESS":
    print(details["document_number"], details["expiry_date"])
else:
    print("Rejected:", details["status_message"])
```

`status_message` names the first problem. Every check digit's result is in the `*_check` keys:

```python
failed = [k for k, v in details.items() if k.endswith("_check") and v == "FAIL"]
# e.g. ["birth_date_check", "final_check"]
```

When no MRZ is found the result is `{"status": "FAILURE", "status_message": "No MRZ detected"}`. Inputs that cannot be
read at all (missing file, undecodable image, invalid Base64 or PDF) raise `ValueError`.

`SUCCESS` means the MRZ is consistent. It does not mean the document is genuine or still valid: an expired document
is `SUCCESS` too.

---

## Strict mode: no automatic repair

By default, a misread character that breaks a check digit is repaired with the recogniser's second choice. When a
wrong value is worse than no value, turn repair off:

```python
details = fast_mrz.get_details("passport.jpg", strict=True)
```

A misread field then gives `status: "FAILURE"`. See [Strict mode](api-reference.md#strict-mode).

---

## Many documents

```python
results = fast_mrz.get_details_batch(["a.jpg", "b.jpg", "c.jpg"])
```

Results come back in input order. An unreadable file becomes a `FAILURE` entry and never stops the batch.
`workers` defaults to the number of CPUs, at most 8. Expect about 1.5x the throughput of a plain loop on a 4-core
CPU, since OpenCV already uses several cores within each image.

---

## Async web services

The `_async` methods run the read in the event loop's thread pool, so FastAPI, aiohttp and other async services
keep answering other requests while an image is read:

```python
from fastapi import FastAPI, UploadFile
from fastmrz import FastMRZ

app = FastAPI()
fast_mrz = FastMRZ()   # once, at startup

@app.post("/mrz")
async def read_mrz(file: UploadFile):
    return await fast_mrz.get_details_async(await file.read(), input_type="bytes")
```

Available: `get_details_async`, `get_details_batch_async`, `read_async`, `get_mrz_image_async`,
`get_face_image_async`. See [Async methods](api-reference.md#async-methods).

---

## Where the MRZ is

`read()` returns the MRZ lines with their position in the image, the character size and the recogniser confidence:

```python
reading = fast_mrz.read("data/td3.jpg")   # MRZReading, or None if no MRZ
reading.mrz_type        # "TD3"
reading.lines           # ("P<UTOERIKSSON<<...", "L898902C36UTO...")
reading.quads           # one box per line: (TL, TR, BR, BL) in image pixels
reading.char_pitch_px   # pixels per character; the MRZ prints 2.54 mm per character
reading.confidence      # 0 to 1
```

Use it to mask or redact the MRZ, or to check the capture quality. See [`read`](api-reference.md#read).

---

## Images of the document

```python
import cv2

strip = fast_mrz.get_mrz_image("data/td3.jpg")   # the MRZ lines as the recogniser saw them, grey
face = fast_mrz.get_face_image("data/td3.jpg")   # the holder's portrait, upright BGR crop

if face is not None:
    cv2.imwrite("portrait.jpg", face)
```

Both return `None` when nothing is found. `get_face_image` finds the portrait where ICAO 9303 places it relative to
the MRZ; on TD1 cards the portrait is on the other side, so it is found only when both sides are in one image. See
[`get_face_image`](api-reference.md#get_face_image).

When you need the parsed fields and the crops from the same document, call `read()` once and pass `reading` to the
image helpers so the MRZ search does not run again:

```python
reading = fast_mrz.read("data/td3.jpg")
if reading is not None:
    details = reading.details()
    strip = fast_mrz.get_mrz_image("data/td3.jpg", reading=reading)
    face = fast_mrz.get_face_image("data/td3.jpg", reading=reading)
```

---

## Validate MRZ text

```python
fast_mrz.validate_mrz("P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10")
# {"is_valid": True, "status_message": "The given mrz is valid"}
```

---

## Build an MRZ

`generate_mrz` builds the MRZ of a TD1, TD2, TD3, MRVA or MRVB document from its fields, with every check digit
computed. Its arguments match the keys of the `get_details` result:

```python
from fastmrz import generate_mrz

mrz = generate_mrz("TD3", document_code="P", issuer_code="UTO", surname="Eriksson", given_name="Anna Maria",
                   document_number="L898902C3", nationality_code="UTO", birth_date="1974-08-12", sex="F",
                   expiry_date="2012-04-15", optional_data="ZE184226B")
```

Use it to make test data. See [`generate_mrz`](api-reference.md#generate_mrz).

---

## Next Steps

- [Command line](cli.md): the same tasks from the shell
- [API reference](api-reference.md): every method, argument and output key
- [How it works](how-it-works.md): the processing pipeline
- [Limitations](limitations.md): what FastMRZ does not do
