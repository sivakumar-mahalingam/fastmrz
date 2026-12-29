"""FastMRZ: locate, read and validate the Machine Readable Zone of travel documents."""
from __future__ import annotations

import asyncio
import base64
import functools
import os
import threading
import warnings
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Literal, Optional, Tuple, Union, overload

import cv2
import numpy as np

from . import parser
from .detector import find_candidates, measure_line, refine_candidate, warp_line
from .face import FaceDetector, find_portrait
from .recognizer import LINE_H, LINE_W, Recognizer

__all__ = ["FastMRZ", "InputData", "InputType", "MRZDetails", "MRZReading"]

#: Accepted ``input_type`` values.
InputType = Literal["imagepath", "numpy", "base64", "bytes", "pdf", "text"]
#: Anything ``get_details`` can read: a path, an image array, base64 text, encoded bytes or MRZ text.
InputData = Union[str, "os.PathLike[str]", bytes, bytearray, np.ndarray]
#: Parsed result: every value is a string (dates are ``YYYY-MM-DD``).
MRZDetails = Dict[str, str]

async def _in_thread(func, *args, **kwargs):
    """Run a blocking call in the event loop's default thread pool and await its result."""
    if hasattr(asyncio, "to_thread"):     # Python 3.9+
        return await asyncio.to_thread(func, *args, **kwargs)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, functools.partial(func, *args, **kwargs))


#: A point ``(x, y)`` in image pixels.
Point = Tuple[float, float]
#: Four corners: top-left, top-right, bottom-right, bottom-left, in text orientation.
Quad = Tuple[Point, Point, Point, Point]

_NO_MRZ = {"status": "FAILURE", "status_message": "No MRZ detected"}
_MAX_EDITS = 6
_PDF_DPI = 200
_PDFIUM_LOCK = threading.Lock()   # PDFium is not thread-safe


@dataclass(frozen=True)
class MRZReading:
    """Where the MRZ is and what it says, as returned by :meth:`FastMRZ.read`.

    All coordinates are pixels of the image the MRZ was found in: the input
    image itself, or for PDF input the page rendered at 200 dpi (see ``page``
    and ``image_size``). Corners are given in text orientation, so for an
    upside-down document the top-left corner of a line is near the bottom right
    of the image.

    Attributes:
        mrz_type: ``"TD1"``, ``"TD2"``, ``"TD3"``, ``"MRVA"``, ``"MRVB"`` or ``"FRA_ID"``
            (French ID card 1995-2021).
        lines: The MRZ lines, top line first, as returned by ``get_details``
            with ``ignore_parse=True``.
        quads: One quad per line, top line first, each ``(TL, TR, BR, BL)``.
            These are the detector boxes, padded on purpose: about 0.9 x the
            line height of margin left and right, about 1.55 x the glyph height
            tall, and all lines share the same horizontal extent. Good for
            cropping or masking the whole line; not a tight text bound.
        text_quads: One entry per line (same order and corner convention): the
            quad around the printed characters only, or ``None`` for a line whose
            ink could not be measured. ``quads`` is always available for masking.
        char_pitch_px: Estimated distance between consecutive characters, in
            pixels, averaged over the measured lines; ``None`` if no line could be
            measured. ICAO 9303 prints the MRZ at 2.54 mm per character, so
            ``char_pitch_px / 2.54`` estimates the pixels per millimetre near the
            MRZ. It is consistent across rotation and resizing but has not been
            validated against independently measured ground truth.
        confidence: Recogniser confidence, 0 to 1: the mean of ``line_confidences``.
        line_confidences: Mean character confidence of each line.
        image_size: ``(width, height)`` of the image the coordinates refer to.
        page: Zero-based page index for PDF input, ``None`` otherwise.
    """

    mrz_type: str
    lines: Tuple[str, ...]
    quads: Tuple[Quad, ...]
    text_quads: Tuple[Optional[Quad], ...]
    char_pitch_px: Optional[float]
    confidence: float
    line_confidences: Tuple[float, ...]
    image_size: Tuple[int, int]
    page: Optional[int] = None
    _crop_quads: Optional[Tuple[Quad, ...]] = field(default=None, repr=False, compare=False)

    @property
    def text(self) -> str:
        """The MRZ lines joined by newlines."""
        return "\n".join(self.lines)

    def details(self, include_checkdigit: bool = True) -> MRZDetails:
        """Parse :attr:`lines` into structured fields, as :meth:`FastMRZ.get_details` returns them."""
        return parser.parse(self.lines, include_checkdigit=include_checkdigit)

    def to_dict(self) -> Dict[str, Any]:
        """Return the reading as JSON-serialisable built-in types.

        Tuples become lists; an unmeasured ``text_quads`` entry becomes ``None``
        (JSON ``null``).
        """
        def quads(qs):
            return [None if q is None else [[x, y] for x, y in q] for q in qs]
        return {
            "mrz_type": self.mrz_type,
            "lines": list(self.lines),
            "quads": quads(self.quads),
            "text_quads": quads(self.text_quads),
            "char_pitch_px": self.char_pitch_px,
            "confidence": self.confidence,
            "line_confidences": list(self.line_confidences),
            "image_size": list(self.image_size),
            "page": self.page,
        }


def _as_quad(points) -> Quad:
    return tuple((round(float(x), 2), round(float(y), 2)) for x, y in np.asarray(points, np.float64))


class _Reading:
    """One decoded MRZ candidate."""

    __slots__ = ("mrz_type", "lines", "confidence", "line_confidences", "passed", "total", "quads", "flip",
                 "edits", "bad_dates", "bad_codes")

    def __init__(self, mrz_type, lines, line_confidences, quads, flip, edits):
        # quads: one per line in reading order; with flip=True (upside-down text)
        # their corners are still in detector order, see warp_line
        self.mrz_type, self.lines, self.quads, self.flip = mrz_type, lines, quads, flip
        self.line_confidences = [float(c) for c in line_confidences]
        self.confidence = float(np.mean(self.line_confidences))
        self.edits = edits
        status = parser.check_status(mrz_type, lines)
        self.passed, self.total = sum(status.values()), len(status)
        self.bad_dates = parser.bad_dates(mrz_type, lines)
        self.bad_codes = parser.bad_codes(mrz_type, lines)

    @property
    def valid(self):
        return self.passed == self.total

    @property
    def score(self):
        return 1.5 * self.passed / float(self.total) + self.confidence - 0.25 * self.edits - 1.0 * self.bad_dates - 0.5 * self.bad_codes

    @property
    def clean(self):
        """Confident read that needed (almost) no structural repair."""
        return self.confidence >= 0.9 and self.edits <= 2 and not self.bad_dates

    @property
    def plausible(self):
        """Looks like an MRZ even though not every check digit matches."""
        return self.valid or (self.confidence >= 0.8 and self.edits <= 3)


class FastMRZ:
    """Extract MRZ data from images of passports, ID cards and visas.

    Args:
        tesseract_path: Deprecated and ignored (Tesseract is no longer used);
            passing it raises a ``FutureWarning``.
        tessdata_path: Deprecated and ignored, like ``tesseract_path``.
        model_path: Optional path to a replacement recogniser ONNX model.
            Defaults to the model shipped in ``fastmrz/model``.

    One instance can be shared by several threads.
    """

    def __init__(self, tesseract_path: str = "", tessdata_path: str = "",
                 model_path: Optional[Union[str, "os.PathLike[str]"]] = None) -> None:
        for name, value in (("tesseract_path", tesseract_path), ("tessdata_path", tessdata_path)):
            if value:
                warnings.warn(
                    "FastMRZ(%s=...) is deprecated and ignored: Tesseract is no longer used. "
                    "Remove the argument; it will be dropped in a future release." % name,
                    FutureWarning, stacklevel=2)
        self.recognizer = Recognizer(model_path)
        self._face_detector: Optional[FaceDetector] = None    # loaded on first get_face_image
        self._face_lock = threading.Lock()

    # ------------------------------------------------------------------ input
    @staticmethod
    def _to_gray(image):
        if image is None or not isinstance(image, np.ndarray) or image.size == 0:
            raise ValueError("Input is not a valid image.")
        if image.dtype != np.uint8:
            image = cv2.normalize(image, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
        if image.ndim == 2:
            return image
        if image.ndim == 3 and image.shape[2] == 1:
            return image[:, :, 0]
        if image.ndim == 3 and image.shape[2] >= 3:
            return cv2.cvtColor(np.ascontiguousarray(image[:, :, :3]), cv2.COLOR_BGR2GRAY)
        raise ValueError("Input is not a valid image.")

    @staticmethod
    def _decode_bytes(data):
        if not data:    # cv2.imdecode raises cv2.error on an empty buffer
            raise ValueError("Input is not a valid image.")
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("Input is not a valid image.")
        return image

    def _load(self, input_data, input_type):
        if input_type == "imagepath":
            path = os.fspath(input_data)
            if not os.path.isfile(path):
                raise ValueError("Input is not a valid image file.")
            with open(path, "rb") as fh:
                return self._decode_bytes(fh.read())
        if input_type == "numpy":
            if not isinstance(input_data, np.ndarray):
                raise ValueError("Input is not a valid NumPy array.")
            return input_data
        if input_type == "base64":
            if isinstance(input_data, str) and input_data.startswith("data:") and "," in input_data:
                input_data = input_data.split(",", 1)[1]
            try:
                raw = base64.b64decode(input_data)
            except Exception:
                raise ValueError("Input is not a valid base64 string.")
            return self._decode_bytes(raw)
        if input_type == "bytes":
            return self._decode_bytes(bytes(input_data))
        raise ValueError("Unsupported input_type: %s" % input_type)

    @staticmethod
    def _open_pdf(input_data):
        try:
            import pypdfium2 as pdfium  # type: ignore[import-untyped]
        except ImportError:
            raise ValueError('PDF input needs pypdfium2: pip install pypdfium2')
        if not isinstance(input_data, (bytes, bytearray)):
            input_data = os.fspath(input_data)
        with _PDFIUM_LOCK:
            try:
                return pdfium.PdfDocument(bytes(input_data) if isinstance(input_data, bytearray) else input_data)
            except Exception:
                raise ValueError("Input is not a valid PDF.")

    @staticmethod
    def _render_pdf_page(doc, page_index, dpi=_PDF_DPI, grayscale=True):
        with _PDFIUM_LOCK:
            page = doc[page_index]
            try:
                bitmap = page.render(scale=dpi / 72, grayscale=grayscale)
                try:
                    arr = bitmap.to_numpy()
                    if grayscale:
                        return (arr[:, :, 0] if arr.ndim == 3 else arr).copy()
                    return arr[:, :, :3].copy()    # pypdfium2 renders BGR(A), as OpenCV uses
                finally:
                    bitmap.close()
            finally:
                page.close()

    @classmethod
    def _pdf_pages(cls, input_data, dpi=_PDF_DPI, max_pages=10, grayscale=True):
        """Render PDF pages (path or bytes) to grey (or BGR) images with pypdfium2.

        PDFium is not thread-safe, so every PDFium call runs under ``_PDFIUM_LOCK``. The lock is
        released before each page is yielded: only rendering is serialised, detection and
        recognition of the pages stay parallel in ``get_details_batch``.
        """
        doc = cls._open_pdf(input_data)
        with _PDFIUM_LOCK:
            n_pages = min(len(doc), max_pages)
        try:
            for i in range(n_pages):
                yield cls._render_pdf_page(doc, i, dpi=dpi, grayscale=grayscale)
        finally:
            with _PDFIUM_LOCK:
                doc.close()

    @classmethod
    def _load_pdf_page(cls, input_data, page_index, dpi=_PDF_DPI, grayscale=True):
        doc = cls._open_pdf(input_data)
        try:
            with _PDFIUM_LOCK:
                total = len(doc)
            if page_index < 0 or page_index >= total:
                raise ValueError(f"reading.page {page_index} is out of range for PDF with {total} page(s).")
            return cls._render_pdf_page(doc, page_index, dpi=dpi, grayscale=grayscale)
        finally:
            with _PDFIUM_LOCK:
                doc.close()

    def _load_for_reading(self, input_data, input_type, caller, reading: MRZReading, *, grayscale: bool) -> np.ndarray:
        """Load the image/page referenced by ``reading`` without running MRZ search."""
        if input_type == "text":
            raise ValueError("%s() needs an image: input_type='text' has no image to locate the MRZ in." % caller)
        if input_type == "pdf":
            if reading.page is None:
                raise ValueError(f"{caller}() requires reading.page to be set when input_type='pdf'.")
            image = self._load_pdf_page(input_data, reading.page, grayscale=grayscale)
        else:
            loaded = self._load(input_data, input_type)
            image = self._to_gray(loaded) if grayscale else self._to_bgr(loaded)
        h, w = image.shape[:2]
        if (int(w), int(h)) != tuple(reading.image_size):
            raise ValueError(f"reading.image_size {reading.image_size} does not match image size {(int(w), int(h))}.")
        return image

    # ---------------------------------------------------------------- reading
    def _evaluate(self, gray, candidates, strict=False):
        """Recognise candidate blocks (both reading directions) and return the readings."""
        candidates = [refine_candidate(gray, c) for c in candidates]
        strips, index = [], []
        for ci, cand in enumerate(candidates):
            for flip in (False, True):
                quads = cand["quads"][::-1] if flip else cand["quads"]
                for q in quads:
                    strips.append(warp_line(gray, q, LINE_W, LINE_H, flip=flip))
                index.append((ci, flip, len(quads)))
        results = self.recognizer(strips)
        readings, pos = [], 0
        for ci, flip, n in index:
            chunk = results[pos:pos + n]
            pos += n
            texts = [c[0] for c in chunk]
            mrz_type, lines, edits = parser.repair(texts, [c[1] for c in chunk], strict=strict)
            if mrz_type is None or edits > _MAX_EDITS:
                continue    # not MRZ shaped: a real zone never needs that much repair
            quads = candidates[ci]["quads"]
            readings.append(_Reading(mrz_type, lines, [c[2] for c in chunk], quads[::-1] if flip else quads,
                                     flip, edits))
        return readings

    def _stages(self, gray):
        """Detector settings from cheap/common to exhaustive."""
        long_side = max(gray.shape[:2])
        yield dict(long_sides=(1024,), rotations=(0, 90))
        yield dict(long_sides=(1024,), iso=True, smear=9)
        yield dict(long_sides=(1024,), iso=True, smear=17)
        extra = [640]
        if long_side > 1400:
            extra.append(1600)
        if long_side > 2400:
            extra.append(2400)
        yield dict(long_sides=tuple(extra), rotations=(0, 90))
        yield dict(long_sides=tuple(extra), iso=True, smear=11)
        yield dict(long_sides=(1024,), rotations=(0, 90), smear=41)
        yield dict(long_sides=(1024,), rotations=(0, 90), smear=15)
        yield dict(long_sides=(1024,), iso=True, smear=13)
        # diagonal documents: straighten by +-45 degrees and use the directional detector
        yield dict(long_sides=(1024,), rotations=(45, -45))
        yield dict(long_sides=(1024,), rotations=(30, -30, 60, -60))

    def _read(self, image, strict=False):
        gray = self._to_gray(image)
        best = None
        agree = {}    # text read without any repair -> number of detector stages that produced it
        for stage in self._stages(gray):
            candidates = find_candidates(gray, **stage)
            stage_best = None
            # the top candidate alone usually settles it; the rest are read in groups of three
            for start, stop in [(0, 1)] + [(i, i + 3) for i in range(1, len(candidates), 3)]:
                for r in self._evaluate(gray, candidates[start:stop], strict=strict):
                    if stage_best is None or r.score > stage_best.score:
                        stage_best = r
                    if best is None or r.score > best.score:
                        best = r
                if best is not None and best.valid and best.edits <= 1 and not best.bad_dates:
                    return best
            if best is not None and best.clean and (best.valid or not strict):
                # readable MRZ whose check digits are simply wrong. In strict mode a failing
                # check may be a misread that another detector setting reads correctly, so
                # keep searching until two stages agree (below).
                break
            if stage_best is not None and stage_best.lines == best.lines and (
                    (best.valid and not best.bad_dates and not best.bad_codes)
                    or (stage_best.edits == 0 and best.edits == 0 and best.confidence >= 0.95)):
                # two independent detector settings agree on the best reading: either a valid
                # MRZ that needed repairs, or an unrepaired read of an unusual document
                # (wrong check digit, specimen date). More searching would not change it.
                key = tuple(best.lines)
                agree[key] = agree.get(key, 0) + 1
                if agree[key] >= 2:
                    break
        if best is None:
            return None
        if best.plausible:
            return best
        # strict mode keeps low-confidence readings that fail a check, as long as at least half
        # of the check digits pass and the read needed few structural fixes (as for plausible):
        # that is an MRZ, and the caller is told which check failed instead of "No MRZ detected"
        # (by default such a reading would have been repaired)
        if strict and 2 * best.passed >= best.total and best.edits <= 3:
            return best
        return None

    def _find(self, input_data, input_type, caller, strict=False):
        """Locate and read the MRZ: the one search behind every public method.

        Returns ``(reading, gray, page)``: the best ``_Reading`` (or ``None``),
        the grey image it refers to and the PDF page index (``None`` for images).
        """
        if input_type == "text":
            raise ValueError("%s() needs an image: input_type='text' has no image to locate the MRZ in." % caller)
        if input_type == "pdf":
            for i, gray in enumerate(self._pdf_pages(input_data)):
                reading = self._read(gray, strict=strict)
                if reading is not None:
                    return reading, gray, i
            return None, None, None
        gray = self._to_gray(self._load(input_data, input_type))
        return self._read(gray, strict=strict), gray, None

    # -------------------------------------------------------------------- API
    def read(self, input_data: InputData, input_type: InputType = "imagepath", *,
             strict: bool = False) -> Optional[MRZReading]:
        """Locate and read the MRZ of one document, with its position in the image.

        Args:
            input_data, input_type: As for :meth:`get_details`, except that
                ``"text"`` is not supported (there is no image to locate the MRZ in).
            strict: As for :meth:`get_details`.

        Returns:
            A :class:`MRZReading` with the MRZ lines, one quad per line, the
            character pitch, the recogniser confidence and, for PDF input, the
            page; ``None`` when no MRZ is found. Only the best MRZ of the image is
            returned: to find several documents on one page, mask
            ``reading.quads`` and call ``read`` again.

        Raises:
            ValueError: The input cannot be read, or ``input_type`` is ``"text"``.
        """
        reading, gray, page = self._find(input_data, input_type, "read", strict=strict)
        if reading is None:
            return None
        quads, crop_quads, text_quads, pitches = [], [], [], []
        for q, line in zip(reading.quads, reading.lines):
            tight, pitch = measure_line(gray, np.float32(q), len(line), flip=reading.flip)
            text_q = self._text_quad(reading, q)
            crop_quads.append(tuple((float(x), float(y)) for x, y in text_q.tolist()))
            quads.append(_as_quad(text_q))
            text_quads.append(None if tight is None else _as_quad(tight))
            if pitch is not None:
                pitches.append(pitch)
        h, w = gray.shape[:2]
        return MRZReading(
            mrz_type=reading.mrz_type,
            lines=tuple(reading.lines),
            quads=tuple(quads),
            text_quads=tuple(text_quads),
            char_pitch_px=round(float(np.mean(pitches)), 3) if pitches else None,
            confidence=reading.confidence,
            line_confidences=tuple(reading.line_confidences),
            image_size=(int(w), int(h)),
            page=page,
            _crop_quads=tuple(crop_quads),
        )

    @overload
    def get_details(self, input_data: InputData, input_type: InputType = ...,
                    ignore_parse: Literal[False] = ..., include_checkdigit: bool = ..., *,
                    strict: bool = ...) -> MRZDetails: ...

    @overload
    def get_details(self, input_data: InputData, input_type: InputType,
                    ignore_parse: Literal[True], include_checkdigit: bool = ..., *,
                    strict: bool = ...) -> str: ...

    @overload
    def get_details(self, input_data: InputData, input_type: InputType = ..., *,
                    ignore_parse: Literal[True], include_checkdigit: bool = ...,
                    strict: bool = ...) -> str: ...

    @overload
    def get_details(self, input_data: InputData, input_type: InputType = ...,
                    ignore_parse: bool = ..., include_checkdigit: bool = ..., *,
                    strict: bool = ...) -> Union[MRZDetails, str]: ...

    def get_details(self, input_data: InputData, input_type: InputType = "imagepath",
                    ignore_parse: bool = False, include_checkdigit: bool = True, *,
                    strict: bool = False) -> Union[MRZDetails, str]:
        """Read and parse the MRZ of one document.

        Args:
            input_data: The document, in the form given by ``input_type``.
            input_type: One of

                - ``"imagepath"``: path to an image file (str or ``pathlib.Path``)
                - ``"numpy"``: image array, BGR colour or greyscale
                - ``"base64"``: base64 encoded image file, ``data:`` URIs allowed
                - ``"bytes"``: encoded image file (JPEG, PNG, ...)
                - ``"pdf"``: path or bytes of a PDF; the first page (of up to 10)
                  with an MRZ is used.
                - ``"text"``: MRZ text with lines separated by newlines; only parsed,
                  never auto-corrected
            ignore_parse: Return the raw MRZ text instead of the parsed fields.
            include_checkdigit: Include the ``*_checkdigit`` keys in the result.
            strict: Do not correct the read to make the check digits pass. By
                default a field whose check digit fails is repaired with the
                recogniser's second-choice characters, and an issuing state that
                nearly matches the nationality is aligned with it. With
                ``strict=True`` the MRZ is returned as read (only line length and
                the character type of each position are enforced), so a misread
                field gives ``status="FAILURE"`` instead of a guessed value. No
                effect on ``input_type="text"``, which is never corrected.

        Returns:
            With ``ignore_parse=True`` the MRZ lines joined by ``"\\n"``, or ``""`` when
            no MRZ is found. Otherwise a dict of strings: ``mrz_type``,
            ``document_code``, ``issuer_code``, ``document_number``, ``surname``,
            ``given_name``, ``nationality_code``, ``birth_date``, ``sex``,
            ``expiry_date``, the optional data fields, the check digits,
            ``mrz_text``, ``status`` (``"SUCCESS"`` / ``"FAILURE"``) and, on
            failure, ``status_message``. See the README for the full table.

        Raises:
            ValueError: The input cannot be read (missing file, undecodable image,
                bad base64, unsupported ``input_type``, PDF without pypdfium2).
        """
        if input_type == "text":
            lines = parser.clean_text(input_data)
            if ignore_parse:
                return "\n".join(lines)
            return parser.parse(lines, include_checkdigit=include_checkdigit)
        reading = self._find(input_data, input_type, "get_details", strict=strict)[0]
        if reading is None:
            return "" if ignore_parse else dict(_NO_MRZ)
        if ignore_parse:
            return "\n".join(reading.lines)
        return parser.parse(reading.lines, include_checkdigit=include_checkdigit)

    def get_details_batch(self, inputs: Iterable[InputData], input_type: InputType = "imagepath",
                          ignore_parse: bool = False, include_checkdigit: bool = True,
                          workers: Optional[int] = None, *, strict: bool = False) -> List[Union[MRZDetails, str]]:
        """Read many documents in parallel.

        Args:
            inputs: The documents, all of the same ``input_type``.
            input_type, ignore_parse, include_checkdigit, strict: As for :meth:`get_details`.
            workers: Number of threads. Defaults to the number of CPUs, at most 8;
                ``1`` reads sequentially.

        Returns:
            One result per input, in input order, as :meth:`get_details` would
            return it. An input that cannot be read does not stop the batch: its
            result is ``{"status": "FAILURE", "status_message": <reason>}``, or
            ``""`` with ``ignore_parse=True``.
        """
        inputs = list(inputs)
        if workers is None:
            workers = min(8, os.cpu_count() or 1)

        def one(item):
            try:
                return self.get_details(item, input_type=input_type, ignore_parse=ignore_parse,
                                        include_checkdigit=include_checkdigit, strict=strict)
            except ValueError as exc:
                return "" if ignore_parse else {"status": "FAILURE", "status_message": str(exc)}

        if workers <= 1 or len(inputs) <= 1:
            return [one(x) for x in inputs]
        with ThreadPoolExecutor(max_workers=min(workers, len(inputs))) as pool:
            return list(pool.map(one, inputs))

    def get_mrz_image(self, input_data: InputData, input_type: InputType = "imagepath", *,
                      strict: bool = False, reading: Optional[MRZReading] = None) -> Optional[np.ndarray]:
        """Return the MRZ as the recogniser saw it.

        Args:
            input_data, input_type: As for :meth:`get_details` (``"text"`` is not
                supported).
            strict: As for :meth:`get_details`. It can change which MRZ is
                found, because readings are compared on their check digits.
                Ignored when ``reading`` is provided.
            reading: An earlier :class:`MRZReading` from :meth:`read`. When given,
                the MRZ search is skipped and its quads and PDF page are reused.

        Returns:
            A greyscale ``uint8`` array: the rectified MRZ lines stacked top to
            bottom, each 32 x 640 pixels (so 64 x 640 for two lines, 96 x 640 for
            TD1). ``None`` when no MRZ is found.

        Raises:
            ValueError: The input cannot be read, ``input_type`` is ``"text"``,
                or ``reading.image_size`` does not match the image.
        """
        if reading is not None:
            gray = self._load_for_reading(input_data, input_type, "get_mrz_image", reading, grayscale=True)
            quads = reading._crop_quads if reading._crop_quads is not None else reading.quads
            if not quads:
                return None
            return np.vstack([warp_line(gray, q, LINE_W, LINE_H) for q in quads])
        found, gray, _ = self._find(input_data, input_type, "get_mrz_image", strict=strict)
        if found is None:
            return None
        return np.vstack([warp_line(gray, q, LINE_W, LINE_H, flip=found.flip) for q in found.quads])

    @staticmethod
    def _text_quad(reading, quad):
        """A line quad of ``reading`` with its corners in text orientation."""
        quad = np.float32(quad)
        return quad[[2, 3, 0, 1]] if reading.flip else quad

    @property
    def face_detector(self) -> FaceDetector:
        """The face detector used by :meth:`get_face_image`, loaded on first use."""
        if self._face_detector is None:
            with self._face_lock:
                if self._face_detector is None:
                    self._face_detector = FaceDetector()
        return self._face_detector

    def get_face_image(self, input_data: InputData, input_type: InputType = "imagepath", *,
                       strict: bool = False, reading: Optional[MRZReading] = None) -> Optional[np.ndarray]:
        """Return the holder's portrait from the document.

        The MRZ is read first: it gives the document's orientation and scale. The image is
        turned so the MRZ reads left to right, and a face detector (YuNet, bundled, run with
        OpenCV) looks for the portrait where ICAO 9303 places it: left of centre, above the MRZ,
        on TD2, TD3, MRV-A, MRV-B and the French ID card. On a TD1 card the portrait is on the
        front and the MRZ on the back, so a portrait is only found when both sides are in the
        image; any face outside the MRZ is then accepted.

        Args:
            input_data, input_type: As for :meth:`get_details` (``"text"`` is not supported).
                PDF pages are rendered in colour at 200 dpi.
            strict: As for :meth:`get_details`. It can change which MRZ is found.
                Ignored when ``reading`` is provided.
            reading: An earlier :class:`MRZReading` from :meth:`read`. When given,
                the MRZ search is skipped and its quads, type and PDF page are reused.

        Returns:
            The portrait as a BGR ``uint8`` array, upright (also for rotated or upside-down
            documents), cropped head and shoulders around the detected face. ``None`` when
            no MRZ or no face is found.

        Raises:
            ValueError: The input cannot be read, ``input_type`` is ``"text"``,
                or ``reading.image_size`` does not match the image.
        """
        if reading is not None:
            image = self._load_for_reading(input_data, input_type, "get_face_image", reading, grayscale=False)
            raw_quads = reading._crop_quads if reading._crop_quads is not None else reading.quads
            if not raw_quads:
                return None
            quads = [np.float32(q) for q in raw_quads]
            return find_portrait(image, quads, reading.mrz_type, self.face_detector)
        if input_type == "text":
            raise ValueError("get_face_image() needs an image: input_type='text' has no image to locate the MRZ in.")
        found = image = None
        if input_type == "pdf":
            for page in self._pdf_pages(input_data, grayscale=False):
                found = self._read(self._to_gray(page), strict=strict)
                if found is not None:
                    image = page
                    break
        else:
            image = self._to_bgr(self._load(input_data, input_type))
            found = self._read(self._to_gray(image), strict=strict)
        if found is None:
            return None
        quads = [self._text_quad(found, q) for q in found.quads]
        return find_portrait(image, quads, found.mrz_type, self.face_detector)

    @staticmethod
    def _to_bgr(image):
        gray = FastMRZ._to_gray(image)    # validates the image
        if image.ndim == 3 and image.shape[2] >= 3 and image.dtype == np.uint8:
            return np.ascontiguousarray(image[:, :, :3])
        if image.ndim == 3 and image.shape[2] >= 3:
            return cv2.normalize(np.ascontiguousarray(image[:, :, :3]), None, 0, 255,
                                 cv2.NORM_MINMAX).astype(np.uint8)
        return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)

    # Async variants: each runs the synchronous method above in the event loop's default thread
    # pool, so the loop stays free while an image is read. Results are identical.

    async def read_async(self, input_data: InputData, input_type: InputType = "imagepath", *,
                         strict: bool = False) -> Optional[MRZReading]:
        """Async variant of :meth:`read`: same arguments, result and exceptions."""
        return await _in_thread(self.read, input_data, input_type, strict=strict)

    @overload
    async def get_details_async(self, input_data: InputData, input_type: InputType = ...,
                                ignore_parse: Literal[False] = ..., include_checkdigit: bool = ..., *,
                                strict: bool = ...) -> MRZDetails: ...

    @overload
    async def get_details_async(self, input_data: InputData, input_type: InputType,
                                ignore_parse: Literal[True], include_checkdigit: bool = ..., *,
                                strict: bool = ...) -> str: ...

    @overload
    async def get_details_async(self, input_data: InputData, input_type: InputType = ..., *,
                                ignore_parse: Literal[True], include_checkdigit: bool = ...,
                                strict: bool = ...) -> str: ...

    @overload
    async def get_details_async(self, input_data: InputData, input_type: InputType = ...,
                                ignore_parse: bool = ..., include_checkdigit: bool = ..., *,
                                strict: bool = ...) -> Union[MRZDetails, str]: ...

    async def get_details_async(self, input_data: InputData, input_type: InputType = "imagepath",
                                ignore_parse: bool = False, include_checkdigit: bool = True, *,
                                strict: bool = False) -> Union[MRZDetails, str]:
        """Async variant of :meth:`get_details`: same arguments, result and exceptions.

        The read runs in the event loop's default thread pool, so other requests are
        served meanwhile. Cancelling the awaiting task does not stop a read that has
        already started; its result is discarded.
        """
        return await _in_thread(self.get_details, input_data, input_type, ignore_parse, include_checkdigit,
                                strict=strict)

    async def get_details_batch_async(self, inputs: Iterable[InputData], input_type: InputType = "imagepath",
                                      ignore_parse: bool = False, include_checkdigit: bool = True,
                                      workers: Optional[int] = None, *,
                                      strict: bool = False) -> List[Union[MRZDetails, str]]:
        """Async variant of :meth:`get_details_batch`: same arguments and result.

        The batch runs in one thread of the event loop's default pool and reads the
        documents with its own ``workers`` threads, as the synchronous method does.
        """
        inputs = list(inputs)    # a generator is consumed here, not in another thread
        return await _in_thread(self.get_details_batch, inputs, input_type, ignore_parse, include_checkdigit,
                                workers, strict=strict)

    async def get_mrz_image_async(self, input_data: InputData, input_type: InputType = "imagepath", *,
                                  strict: bool = False, reading: Optional[MRZReading] = None) -> Optional[np.ndarray]:
        """Async variant of :meth:`get_mrz_image`: same arguments, result and exceptions."""
        return await _in_thread(self.get_mrz_image, input_data, input_type, strict=strict, reading=reading)

    async def get_face_image_async(self, input_data: InputData, input_type: InputType = "imagepath", *,
                                   strict: bool = False, reading: Optional[MRZReading] = None) -> Optional[np.ndarray]:
        """Async variant of :meth:`get_face_image`: same arguments, result and exceptions."""
        return await _in_thread(self.get_face_image, input_data, input_type, strict=strict, reading=reading)

    def validate_mrz(self, mrz_text: str) -> Dict[str, Union[bool, str]]:
        """Check the format and every check digit of an MRZ string.

        Args:
            mrz_text: MRZ lines separated by newlines.

        Returns:
            ``{"is_valid": True, "status_message": "The given mrz is valid"}`` or
            ``{"is_valid": False, "status_message": <first problem found>}``.
        """
        result = parser.parse(parser.clean_text(mrz_text))
        if result.get("status") == "SUCCESS":
            return {"is_valid": True, "status_message": "The given mrz is valid"}
        return {"is_valid": False, "status_message": result.get("status_message")}
