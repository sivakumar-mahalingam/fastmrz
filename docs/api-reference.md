# API Reference

Complete documentation for the FastMRZ Python API.

Type hints are included (`py.typed`), so editors and type checkers see the types below. The package exports:

```python
from fastmrz import FastMRZ, InputData, InputType, MRZDetails, MRZReading, generate_mrz
```

| Name | Definition |
|---|---|
| `FastMRZ` | The main class |
| `InputType` | `Literal["imagepath", "numpy", "base64", "bytes", "pdf", "text"]` |
| `InputData` | `Union[str, os.PathLike[str], bytes, bytearray, numpy.ndarray]` |
| `MRZDetails` | `Dict[str, str]`, the parsed result |
| `MRZReading` | Frozen dataclass returned by `read`: the MRZ lines with their position in the image |
| `generate_mrz` | Function that builds MRZ lines from structured data, see [`generate_mrz`](#generate_mrz) |

---

## FastMRZ Class

The main class for MRZ extraction and validation. One instance can be shared by several threads.

### `__init__`

```python
FastMRZ(
    tesseract_path: str = "",
    tessdata_path: str = "",
    model_path: Optional[Union[str, os.PathLike[str]]] = None,
)
```

Initialize the FastMRZ engine and load the recogniser model.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `tesseract_path` | `str` | `""` | Deprecated and ignored: Tesseract was removed in v3. Passing a value raises a `FutureWarning`. |
| `tessdata_path` | `str` | `""` | Deprecated and ignored, like `tesseract_path`. |
| `model_path` | `str \| PathLike \| None` | `None` | Replacement recogniser ONNX model. Defaults to the bundled `fastmrz/model/mrz_rec.onnx`. |

**Example:**

```python
from fastmrz import FastMRZ

fast_mrz = FastMRZ()

# With a custom recogniser model
fast_mrz = FastMRZ(model_path="models/mrz_rec.onnx")
```

**Raises:**

The model is loaded here, so a missing or invalid `model_path` fails immediately (`OSError` / `cv2.error`).

---

### `get_details`

```python
get_details(
    input_data: InputData,
    input_type: InputType = "imagepath",
    ignore_parse: bool = False,
    include_checkdigit: bool = True,
    *,
    strict: bool = False,
) -> Union[MRZDetails, str]
```

Read and parse the MRZ of one document.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `input_data` | `InputData` | Required | The document, in the form given by `input_type`. |
| `input_type` | `InputType` | `"imagepath"` | One of `"imagepath"`, `"numpy"`, `"base64"`, `"bytes"`, `"pdf"`, `"text"`. See [Input Formats](input-formats.md). |
| `ignore_parse` | `bool` | `False` | If `True`, returns the raw MRZ text instead of the parsed dictionary. |
| `include_checkdigit` | `bool` | `True` | If `True`, includes the `*_checkdigit` fields in the output dictionary. |
| `strict` | `bool` | `False` | Keyword only. If `True`, the MRZ is returned as read: no character is changed to make a check digit pass, and the issuing state is not aligned with the nationality. A misread field then gives `status: "FAILURE"` instead of a guessed value. See [Strict mode](#strict-mode). |

**Returns:**

- If `ignore_parse=False`: a dictionary of strings (see [Output Format](#output-format)). When no MRZ is found: `{"status": "FAILURE", "status_message": "No MRZ detected"}`.
- If `ignore_parse=True`: the MRZ lines joined by `"\n"`, or `""` when no MRZ is found.

**Raises:**

- `ValueError`: the input cannot be read (missing file, undecodable image, bad base64, unsupported `input_type`, PDF input without pypdfium2 installed).

**Examples:**

```python
# From image path (str or pathlib.Path)
result = fast_mrz.get_details("passport.jpg")

# From NumPy array
import cv2
image = cv2.imread("passport.jpg")
result = fast_mrz.get_details(image, input_type="numpy")

# From Base64 string
import base64
with open("passport.jpg", "rb") as f:
    b64 = base64.b64encode(f.read()).decode()
result = fast_mrz.get_details(b64, input_type="base64")

# From encoded image bytes
with open("passport.jpg", "rb") as f:
    result = fast_mrz.get_details(f.read(), input_type="bytes")

# From a PDF
result = fast_mrz.get_details("scan.pdf", input_type="pdf")

# From raw MRZ text
mrz_text = "P<GBRPUDARSAN<<HENERT<<<<<<<<<<<<<<<<<<<<<<<\n7077979792GBR9505209M1704224<<<<<<<<<<<<<<00"
result = fast_mrz.get_details(mrz_text, input_type="text")

# Get raw MRZ text only
raw_mrz = fast_mrz.get_details("passport.jpg", ignore_parse=True)

# Exclude check digits from output
result = fast_mrz.get_details("passport.jpg", include_checkdigit=False)

# Report a misread as FAILURE instead of repairing it
result = fast_mrz.get_details("passport.jpg", strict=True)
```

#### Strict mode

By default, a field whose check digit fails on an image is repaired with the recogniser's own second-choice
characters, and an issuing-state code that differs from the nationality by one or two letters is aligned with it
(see [How It Works](how-it-works.md#step-5-repair)). This recovers most OCR errors, but the result looks the same as a
clean read: a repair can occasionally pick a different value that also satisfies the check digit, and it still
reports `SUCCESS`.

With `strict=True` these corrections are skipped:

| Repair step | Default | `strict=True` |
|---|---|---|
| Line length fitted to the format | Yes | Yes |
| Character type per position (`O` to `0` in a date, `0` to `O` in a name) | Yes | Yes |
| Issuing state aligned with the nationality | Yes | No |
| Second-choice characters tried in a field whose check digit fails | Yes | No |
| Check digits themselves re-read | Yes | No |

Use it when a wrong value is worse than no value, e.g. identity verification: a `FAILURE` can then be sent for a
retake or manual review. `strict` has no effect on `input_type="text"`, which is never corrected.

When a reading fails a check in strict mode, FastMRZ keeps trying other detector settings, since one of them may read
the character correctly. It stops once two settings agree on a confident reading, otherwise after trying all of them,
so such a failure can take a few times longer than a default read. A low-confidence reading that fails a check is still returned as long as at least half of its check
digits pass, so `status_message` names the failing check rather than saying `"No MRZ detected"`.

!!! note
    Check digits detect reading errors, not forgeries. The algorithm is public, so a forged document can carry valid
    check digits. `SUCCESS` means the MRZ was read consistently, not that the document is genuine.

---

### `get_details_batch`

```python
get_details_batch(
    inputs: Iterable[InputData],
    input_type: InputType = "imagepath",
    ignore_parse: bool = False,
    include_checkdigit: bool = True,
    workers: Optional[int] = None,
    *,
    strict: bool = False,
) -> List[Union[MRZDetails, str]]
```

Read many documents in parallel on a thread pool.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `inputs` | `Iterable[InputData]` | Required | The documents, all of the same `input_type`. |
| `input_type`, `ignore_parse`, `include_checkdigit`, `strict` | | | As for `get_details`. |
| `workers` | `int \| None` | `None` | Number of threads. Defaults to the number of CPUs, at most 8. `1` reads sequentially. |

**Returns:**

One result per input, **in input order**, as `get_details` would return it. An input that cannot be read does not stop the batch: its result is `{"status": "FAILURE", "status_message": <reason>}`, or `""` with `ignore_parse=True`.

**Example:**

```python
results = fast_mrz.get_details_batch(["a.jpg", "b.jpg", "missing.jpg"])
# [{... "status": "SUCCESS"}, {...}, {"status": "FAILURE", "status_message": "Input is not a valid image file."}]
```

Expect about 1.5x the throughput of a plain loop on a 4-core CPU; OpenCV already uses several cores per image.

---

### `read`

```python
read(
    input_data: InputData,
    input_type: InputType = "imagepath",
    *,
    strict: bool = False,
) -> Optional[MRZReading]
```

Locate and read the MRZ of one document, with its position in the image. `get_details` and `get_mrz_image` use the
same search, so all three agree on which MRZ they found.

**Parameters:**

As for `get_details`, including `strict`; `"text"` is not supported (there is no image to locate the MRZ in).

**Returns:**

A `MRZReading`, or `None` when no MRZ is found:

| Attribute | Type | Description |
|---|---|---|
| `mrz_type` | `str` | `"TD1"`, `"TD2"`, `"TD3"`, `"MRVA"`, `"MRVB"` or `"FRA_ID"` |
| `lines` | `Tuple[str, ...]` | The MRZ lines, top line first (`text` joins them with `"\n"`) |
| `quads` | `Tuple[Quad, ...]` | One quad per line, top line first, corners `(TL, TR, BR, BL)` as `(x, y)` floats. Padded detector boxes, see below |
| `text_quads` | `Tuple[Optional[Quad], ...]` | One entry per line: the quad around the printed characters only, or `None` when that line could not be measured |
| `char_pitch_px` | `Optional[float]` | Estimated distance between consecutive characters in pixels, averaged over the measured lines; `None` when no line could be measured |
| `confidence` | `float` | Recogniser confidence, 0 to 1 (mean of `line_confidences`) |
| `line_confidences` | `Tuple[float, ...]` | Mean character confidence of each line |
| `image_size` | `Tuple[int, int]` | `(width, height)` of the image the coordinates refer to |
| `page` | `Optional[int]` | Zero-based page index for PDF input, `None` otherwise |

`details(include_checkdigit=True)` parses `lines` into the same `MRZDetails` dictionary returned by [`get_details`](#get_details), and `to_dict()` returns the reading as JSON-serialisable built-in types (an unmeasured `text_quads` entry is `null`).

**Coordinates.** All points are in pixels of the image the MRZ was found in. For PDF input that is the page rendered
at 200 dpi: use `page` and `image_size` to map back to the PDF (`x_pt = x * page_width_pt / image_size[0]`).

**Orientation.** Corners and line order follow the text, not the image. For an upside-down document the first quad
is the lowest line in the image and its `TL` corner is at the bottom right. A plain perspective warp of a quad to an
upright rectangle gives readable text whatever the rotation of the document.

**Padding.** `quads` are the detector boxes. They are wider and taller than the text on purpose: about 0.9 x the
line height of margin left and right, about 1.55 x the glyph height, and every line shares the same horizontal
extent. Use them to crop or mask a whole line; they are always present. For measurements use `text_quads` or
`char_pitch_px`, and check them for `None`: the ink of a line can fail to measure (glare, a shadow, a damaged
print). The MRZ is printed at 2.54 mm per character (ICAO 9303), so `char_pitch_px / 2.54` estimates the image
resolution in pixels per millimetre near the MRZ. The estimate is consistent across rotation and resizing of the
sample images; it has not been validated against independently measured ground truth.

**Several documents per image.** `read` returns the best MRZ only. To find more, mask `quads` and call `read` again.

**Raises:**

- `ValueError`: the input cannot be read, or `input_type` is `"text"`.

**Example:**

```python
import cv2
import numpy as np

reading = fast_mrz.read("passport.jpg")
if reading is not None:
    print(reading.mrz_type, reading.confidence)
    if reading.char_pitch_px is not None:
        px_per_mm = reading.char_pitch_px / 2.54   # estimate

    # mask the MRZ before sending the image elsewhere
    image = cv2.imread("passport.jpg")
    for quad in reading.quads:
        cv2.fillPoly(image, [np.int32(np.round(quad))], (255, 255, 255))
```

---

### `get_mrz_image`

```python
get_mrz_image(
    input_data: InputData,
    input_type: InputType = "imagepath",
    *,
    strict: bool = False,
    reading: Optional[MRZReading] = None,
) -> Optional[numpy.ndarray]
```

Return the MRZ as the recogniser saw it.

**Parameters:**

As for `get_details`, including `strict`; `"text"` is not supported. Pass `reading` from [`read`](#read) to skip the MRZ search and reuse its quads and PDF page (`strict` is ignored when `reading` is given).

**Returns:**

A greyscale `uint8` array: the rectified MRZ lines stacked top to bottom, each 32 x 640 pixels (so 64 x 640 for two-line formats, 96 x 640 for TD1). `None` when no MRZ is found.

**Raises:**

- `ValueError`: the input cannot be read, `input_type` is `"text"`, or `reading.image_size` does not match the image.

**Example:**

```python
import cv2

strip = fast_mrz.get_mrz_image("passport.jpg")
if strip is not None:
    cv2.imwrite("mrz.png", strip)   # 64 x 640 for a passport
```

---

### `get_face_image`

```python
get_face_image(
    input_data: InputData,
    input_type: InputType = "imagepath",
    *,
    strict: bool = False,
    reading: Optional[MRZReading] = None,
) -> Optional[numpy.ndarray]
```

Return the holder's portrait from the document, for example to compare it with a selfie.

**How it works:**

1. The MRZ is read as in [`read`](#read). It gives the document's orientation and scale.
2. The image is turned so the MRZ reads left to right. Rotated and upside-down documents come out upright.
3. A face detector (YuNet, a 230 KB ONNX model bundled with FastMRZ and run with OpenCV) looks for faces.
4. A face counts as the portrait only where ICAO 9303 places it:

| `mrz_type` | Where the portrait must be |
|---|---|
| `TD3`, `TD2`, `MRVA`, `MRVB`, `FRA_ID` | Same side as the MRZ: left of the MRZ's centre and above it |
| `TD1` | Front side, while the MRZ is on the back. Found only when both sides are in the image; any face outside the MRZ is accepted |

5. The best face is cropped head and shoulders, and the crop never reaches into the MRZ.

**Parameters:**

As for `get_details`, including `strict`; `"text"` is not supported. PDF pages are rendered in colour at 200 dpi. Pass `reading` from [`read`](#read) to skip the MRZ search and reuse its quads, type and PDF page (`strict` is ignored when `reading` is given).

**Returns:**

The portrait as a BGR `uint8` array (3 channels, also for a greyscale input), upright. `None` when no MRZ is found,
or no face is in the portrait area (for example a TD1 back side alone, or a photo too damaged to detect).

**Raises:**

- `ValueError`: the input cannot be read, `input_type` is `"text"`, or `reading.image_size` does not match the image.

**Example:**

```python
import cv2

face = fast_mrz.get_face_image("passport.jpg")
if face is not None:
    cv2.imwrite("portrait.jpg", face)
```

The face detector is loaded on the first call, so `FastMRZ()` stays as fast to create as before. It only finds the
face; it does not compare faces or check that the photo is genuine.

---

### `validate_mrz`

```python
validate_mrz(mrz_text: str) -> Dict[str, Union[bool, str]]
```

Check the format and every check digit of an MRZ string.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `mrz_text` | `str` | Required | MRZ lines separated by newlines. |

**Returns:**

```python
# Valid MRZ
{
    "is_valid": True,
    "status_message": "The given mrz is valid"
}

# Invalid MRZ
{
    "is_valid": False,
    "status_message": "Document number checksum is not matching"
}
```

**Example:**

```python
result = fast_mrz.validate_mrz(
    "P<GBRPUDARSAN<<HENERT<<<<<<<<<<<<<<<<<<<<<<<\n"
    "7077979792GBR9505209M1704224<<<<<<<<<<<<<<00"
)
print(result["is_valid"])  # True
```

---

### Async methods

```python
await get_details_async(input_data, input_type="imagepath", ignore_parse=False, include_checkdigit=True, *, strict=False)
await get_details_batch_async(inputs, input_type="imagepath", ignore_parse=False, include_checkdigit=True, workers=None, *, strict=False)
await read_async(input_data, input_type="imagepath", *, strict=False)
await get_mrz_image_async(input_data, input_type="imagepath", *, strict=False, reading=None)
await get_face_image_async(input_data, input_type="imagepath", *, strict=False, reading=None)
```

Async variants of [`get_details`](#get_details), [`get_details_batch`](#get_details_batch), [`read`](#read),
[`get_mrz_image`](#get_mrz_image) and [`get_face_image`](#get_face_image) for async web services (FastAPI, aiohttp, ...). Calling a synchronous method
there blocks the event loop for the whole read, about 0.05-1 s per image, so every other request waits.

Each async method runs its synchronous method in the event loop's default thread pool (`asyncio.to_thread` on
Python 3.9+, `loop.run_in_executor` on 3.8), so the loop keeps serving other requests during the read.

- Same arguments, results and exceptions as the synchronous method.
- Safe to run concurrently (`asyncio.gather`) on one shared `FastMRZ` instance. Create it once at startup: loading
  the model takes time.
- `get_details_batch_async` runs the batch in one thread, which reads the documents with its own `workers` threads.
- The number of reads that run at the same time is limited by the loop's default thread pool (Python's default is
  `min(32, CPU count + 4)` threads). Set a smaller pool with `loop.set_default_executor(...)` to cap CPU use.
- Cancelling the awaiting task (for example a client disconnect) does not stop a read that has already started; its
  result is discarded.
- No extra dependency. `validate_mrz` and `generate_mrz` only handle text and are fast, so they have no async variant.

**Example (FastAPI):**

```python
from fastapi import FastAPI, File, UploadFile
from fastmrz import FastMRZ

app = FastAPI()
fast_mrz = FastMRZ()   # once, shared by all requests


@app.post("/mrz")
async def read_mrz(file: UploadFile = File(...)):
    data = await file.read()
    return await fast_mrz.get_details_async(data, input_type="bytes")
```

**Example (several documents at once):**

```python
import asyncio
from fastmrz import FastMRZ

fast_mrz = FastMRZ()


async def main():
    results = await asyncio.gather(
        fast_mrz.get_details_async("passport.jpg"),
        fast_mrz.read_async("id_card.jpg"),
    )
    batch = await fast_mrz.get_details_batch_async(["a.jpg", "b.jpg", "c.jpg"])


asyncio.run(main())
```

---

### `generate_mrz`

```python
from fastmrz import generate_mrz

generate_mrz(
    mrz_type: str,
    *,
    document_code: str,
    issuer_code: str,
    surname: str,
    given_name: str = "",
    document_number: str,
    nationality_code: str = "",
    birth_date: str = "",
    sex: str = "",
    expiry_date: str = "",
    optional_data: str = "",
    optional_data_1: str = "",
    optional_data_2: str = "",
) -> str
```

Build the MRZ of a document from its fields, with every check digit computed: the reverse of `get_details`. It is
a module-level function, not a `FastMRZ` method, and needs no model.

The arguments have the same names and formats as the keys of the [output](#output-format), so
`get_details(generate_mrz(...), input_type="text")` returns the same fields with `status: "SUCCESS"`.

**Parameters:**

| Parameter | Formats | Description |
|---|---|---|
| `mrz_type` | | `"TD1"`, `"TD2"`, `"TD3"`, `"MRVA"` or `"MRVB"` |
| `document_code` | all | 1-2 letters, e.g. `"P"`, `"I"`, `"ID"`, `"V"`. Visas (MRVA, MRVB) start with `V`; the other formats must not. |
| `issuer_code` | all | Issuing state, up to 3 letters (`"D"` becomes `D<<`) |
| `surname`, `given_name` | all | Upper-cased, accents removed (`É` to `E`, `Ä` to `A`), other letters transliterated as ICAO 9303 recommends (`Ø` to `OE`, `Æ` to `AE`, `ß` to `SS`), spaces and hyphens become `<`, apostrophes, full stops and commas dropped. A name too long for its field is cut at the field length. |
| `document_number` | all | Letters and digits, up to 9 characters. TD1 also takes longer numbers, which continue in the optional data of line 1 (then `optional_data_1` must be empty). |
| `nationality_code` | all | Up to 3 letters; empty gives `<<<` |
| `birth_date`, `expiry_date` | all | `YYYY-MM-DD` (as `get_details` returns them) or `YYMMDD`. `00` marks an unknown month or day; empty gives `<<<<<<`. |
| `sex` | all | `"M"`, `"F"`, `"X"`, or empty for `<` |
| `optional_data` | TD2, TD3, MRVA, MRVB | At most 7 (TD2), 14 (TD3), 16 (MRVA) or 8 (MRVB) characters |
| `optional_data_1`, `optional_data_2` | TD1 | At most 15 and 11 characters |

`None` is treated like an empty string, so a missing optional field never becomes the text `NONE`.

**Returns:**

The MRZ lines joined by `"\n"`.

**Raises:**

- `ValueError`: unknown `mrz_type`, a missing required field (`document_code`, `issuer_code`, `surname`,
  `document_number`), characters outside A-Z, 0-9 and `<` after the conversions above, an invalid date or sex, a
  field longer than the format allows, or optional data arguments that don't belong to the format.

**Example:**

```python
from fastmrz import generate_mrz

text = generate_mrz(
    "TD3",
    document_code="P",
    issuer_code="UTO",
    surname="Eriksson",
    given_name="Anna Maria",
    document_number="L898902C3",
    nationality_code="UTO",
    birth_date="1974-08-12",
    sex="F",
    expiry_date="2012-04-15",
    optional_data="ZE184226B",
)
print(text)
# P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<
# L898902C36UTO7408122F1204159ZE184226B<<<<<10

# from a parsed result back to the MRZ
details = fast_mrz.get_details(text, input_type="text")
fields = {k: details[k] for k in ("document_code", "issuer_code", "surname", "given_name", "document_number",
                                  "nationality_code", "birth_date", "sex", "expiry_date", "optional_data")}
assert generate_mrz(details["mrz_type"], **fields) == text
```

---

## Output Format

All values are strings. Check-digit keys are left out with `include_checkdigit=False`.

Each check digit also has a `*_check` key with `"PASS"` or `"FAIL"`. These keys come after the other keys and are
always included (also with `include_checkdigit=False` and for `input_type="text"`), so every failing check can be seen,
not only the first one named in `status_message`. They are absent only when the text could not be parsed as an MRZ (`"No MRZ detected"`, or `"Invalid MRZ format"`
for wrong line lengths or characters).

| Key | Formats |
|---|---|
| `document_number_check`, `birth_date_check` | all |
| `expiry_date_check` | all except FRA_ID |
| `optional_data_check` | TD3 |
| `final_check` | TD1, TD2, TD3, FRA_ID |

### TD3 (Passport)

```python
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

### TD1 (ID Card)

```python
{
    "mrz_type": "TD1",
    "document_code": "I",
    "issuer_code": "UTO",
    "document_number": "D23145890",
    "surname": "ERIKSSON",
    "given_name": "ANNA MARIA",
    "document_number_checkdigit": "7",
    "nationality_code": "UTO",
    "birth_date": "1974-08-12",
    "birth_date_checkdigit": "2",
    "sex": "F",
    "expiry_date": "2012-04-15",
    "expiry_date_checkdigit": "9",
    "optional_data_1": "",
    "optional_data_2": "",
    "final_checkdigit": "6",
    "mrz_text": "I<UTOD231458907<<<<<<<<<<<<<<<\n7408122F1204159UTO<<<<<<<<<<<6\nERIKSSON<<ANNA<MARIA<<<<<<<<<<",
    "status": "SUCCESS",
    "document_number_check": "PASS",
    "birth_date_check": "PASS",
    "expiry_date_check": "PASS",
    "final_check": "PASS"
}
```

### TD2

```python
{
    "mrz_type": "TD2",
    "document_code": "I",
    "issuer_code": "UTO",
    "document_number": "D23145890",
    "surname": "ERIKSSON",
    "given_name": "ANNA MARIA",
    "document_number_checkdigit": "7",
    "nationality_code": "UTO",
    "birth_date": "1974-08-12",
    "birth_date_checkdigit": "2",
    "sex": "F",
    "expiry_date": "2012-04-15",
    "expiry_date_checkdigit": "9",
    "optional_data": "",
    "final_checkdigit": "6",
    "mrz_text": "I<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<\nD231458907UTO7408122F1204159<<<<<<<6",
    "status": "SUCCESS",
    "document_number_check": "PASS",
    "birth_date_check": "PASS",
    "expiry_date_check": "PASS",
    "final_check": "PASS"
}
```

### MRVA / MRVB (Visa)

```python
{
    "mrz_type": "MRVA",  # or "MRVB"
    "document_code": "V",
    "issuer_code": "UTO",
    "document_number": "L8988901C",
    "surname": "ERIKSSON",
    "given_name": "ANNA MARIA",
    "document_number_checkdigit": "4",
    "nationality_code": "XXX",
    "birth_date": "1940-09-07",
    "birth_date_checkdigit": "8",
    "sex": "F",
    "expiry_date": "1996-12-10",
    "expiry_date_checkdigit": "9",
    "optional_data": "6ZE184226B",
    "mrz_text": "V<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL8988901C4XXX4009078F96121096ZE184226B<<<<<<",
    "status": "SUCCESS",
    "document_number_check": "PASS",
    "birth_date_check": "PASS",
    "expiry_date_check": "PASS"
}
```

Note: MRVA and MRVB do not include `final_checkdigit` or `optional_data_checkdigit` fields.

### FRA_ID (French ID card 1995-2021)

The same keys as TD2, in the same order, plus `issue_date` and `administrative_code`. The card's MRZ has no
nationality, expiry date or optional data, so those are `""`. See [Supported Documents](supported-documents.md).

```python
{
    "mrz_type": "FRA_ID",
    "document_code": "ID",
    "issuer_code": "FRA",
    "document_number": "940975123400",
    "surname": "DUMONT",
    "given_name": "MARIE ANNE",
    "document_number_checkdigit": "8",
    "nationality_code": "",
    "birth_date": "1985-12-31",
    "birth_date_checkdigit": "6",
    "sex": "F",
    "expiry_date": "",
    "expiry_date_checkdigit": "",
    "optional_data": "",
    "issue_date": "1994-09",
    "administrative_code": "750123",
    "final_checkdigit": "4",
    "mrz_text": "IDFRADUMONT<<<<<<<<<<<<<<<<<<<750123\n9409751234008MARIE<<ANNE<<<8512316F4",
    "status": "SUCCESS",
    "document_number_check": "PASS",
    "birth_date_check": "PASS",
    "final_check": "PASS"
}
```

---

## Field Descriptions

| Key | Formats | Example | Meaning |
|---|---|---|---|
| `mrz_type` | all | `TD3` | `TD1`, `TD2`, `TD3`, `MRVA`, `MRVB` or `FRA_ID` (French ID card 1995-2021) |
| `document_code` | all | `P` | Document type (`P`, `I`, `ID`, `V`, ...) |
| `issuer_code` | all | `UTO` | Issuing state |
| `document_number` | all | `L898902C3` | Long TD1 numbers continued in the optional data are joined |
| `document_number_checkdigit` | all | `6` | |
| `surname` | all | `ERIKSSON` | |
| `given_name` | all | `ANNA MARIA` | Given names separated by spaces |
| `nationality_code` | all | `UTO` | May be empty; always empty for FRA_ID |
| `birth_date` | all | `1974-08-12` | `YYYY-MM-DD`; the raw `YYMMDD` if it isn't a calendar date |
| `birth_date_checkdigit` | all | `2` | |
| `sex` | all | `F` | `M`, `F`, `X` or `<` |
| `expiry_date` | all | `2012-04-15` | `YYYY-MM-DD`; the raw `YYMMDD` if it isn't a calendar date; empty for FRA_ID |
| `expiry_date_checkdigit` | all | `9` | |
| `optional_data` | TD2, TD3, MRVA, MRVB, FRA_ID | `ZE184226B` | Personal number / optional data, fillers removed; empty for FRA_ID |
| `optional_data_checkdigit` | TD3 | `1` | |
| `optional_data_1`, `optional_data_2` | TD1 | | Optional data of line 1 and line 2 |
| `issue_date` | FRA_ID | `1994-09` | Year and month of issue (`YYYY-MM`), the first 4 digits of the card number |
| `administrative_code` | FRA_ID | `750123` | Department and issuing office (line 1, positions 31-36) |
| `final_checkdigit` | TD1, TD2, TD3, FRA_ID | `0` | Composite check digit |
| `mrz_text` | all | | The MRZ lines joined by `\n` |
| `status` | all | `SUCCESS` | `SUCCESS` when the format and every check digit are valid, else `FAILURE` |
| `status_message` | on failure | `Final checksum is not matching` | First problem found |

---

## Error Responses

When extraction or validation fails, the response includes a `status` of `"FAILURE"` and a `status_message`:

| Status Message | Cause |
|----------------|-------|
| `"No MRZ detected"` | No MRZ was found in the image (the result contains only `status` and `status_message`) |
| `"Invalid MRZ format"` | The text does not match any known MRZ format |
| `"Invalid date of birth"` | The birth date is not a calendar date |
| `"Invalid date of expiry"` | The expiry date is not a calendar date |
| `"Document number checksum is not matching"` | Document number check digit validation failed |
| `"Date of birth checksum is not matching"` | Birth date check digit validation failed |
| `"Date of expiry checksum is not matching"` | Expiry date check digit validation failed |
| `"Optional data checksum is not matching"` | Optional data check digit validation failed (TD3) |
| `"Final checksum is not matching"` | Composite check digit validation failed |

---

## Input Validation

Inputs that cannot be read raise `ValueError` with a descriptive message:

| `input_type` | Error |
|---|---|
| `imagepath` | `Input is not a valid image file.` (missing file) / `Input is not a valid image.` (undecodable) |
| `numpy` | `Input is not a valid NumPy array.` / `Input is not a valid image.` (empty or wrong shape) |
| `base64` | `Input is not a valid base64 string.` / `Input is not a valid image.` |
| `bytes` | `Input is not a valid image.` |
| `pdf` | `Input is not a valid PDF.` / `PDF input needs pypdfium2: pip install pypdfium2` (only if pypdfium2 was removed; it is a dependency) |
| anything else | `Unsupported input_type: <value>` |

---

## Next Steps

- Learn about [supported document types](supported-documents.md)
- Understand [checksum validation](checksum-validation.md) in detail
- Review known [limitations](limitations.md)
