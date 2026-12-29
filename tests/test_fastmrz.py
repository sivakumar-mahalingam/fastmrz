import asyncio
import base64
import contextlib
import dataclasses
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import warnings
from unittest import mock
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium

import fastmrz.fastmrz as fastmrz_module
from fastmrz import FastMRZ, MRZReading, __version__, generate_mrz
from fastmrz import cli
from fastmrz import parser
from fastmrz import detector
from fastmrz.detector import measure_line, warp_line
from fastmrz.recognizer import LINE_H, LINE_W

DATA_DIR = Path(__file__).parent.parent / "data"

TD3 = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10"
TD2 = "I<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<\nD231458907UTO7408122F1204159<<<<<<<6"
TD1 = "I<UTOD231458907<<<<<<<<<<<<<<<\n7408122F1204159UTO<<<<<<<<<<<6\nERIKSSON<<ANNA<MARIA<<<<<<<<<<"
MRVA = "V<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL8988901C4XXX4009078F96121096ZE184226B<<<<<<"
MRVB = "V<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<\nL8988901C4XXX4009078F9612109<<<<<<<<"
UK = "P<GBRPUDARSAN<<HENERT<<<<<<<<<<<<<<<<<<<<<<<\n7077979792GBR9505209M1704224<<<<<<<<<<<<<<00"
# French national identity card 1995-2021 (national 2 x 36 layout); fra_id.jpg is td2.jpg with this MRZ
# composed from the glyphs of the original
FRA_ID = "IDFRADUMONT<<<<<<<<<<<<<<<<<<<750123\n9409751234008MARIE<<ANNE<<<8512316F4"

# synthetic Chinese passports: line 2 has no "<" filler
CHN = {
    "chn_passport_scan.jpg": "POCHNZHANG<<WEI<<<<<<<<<<<<<<<<<<<<<<<<<<<<<\nE123456782CHN9001011M3001019LCOCKMNMNEPDA964",
    "chn_passport_photo.jpg": "POCHNLI<<XIAO<MING<<<<<<<<<<<<<<<<<<<<<<<<<<\nEA98765430CHN8512316F2806158MHLPHNPOLNNHA978",
    "chn_passport_rotated.jpg": "POCHNWANG<<FANG<<<<<<<<<<<<<<<<<<<<<<<<<<<<<\nE000123451CHN0202284F3209077KDJNEHFMPMLAB400",
    "chn_passport_lowres.jpg": "POCHNCHEN<<JIAN<GUO<<<<<<<<<<<<<<<<<<<<<<<<<\nEB24680133CHN7707043M2703110NBGLKHKMONPDA292",
}

fast_mrz = FastMRZ()



def make_pdf(*images, size=(600, 420)):
    """PDF with a blank cover page, then one page per JPEG image (page size in points)."""
    doc = pdfium.PdfDocument.new()
    doc.new_page(*size)    # cover page without an MRZ
    for path in images:
        page = doc.new_page(*size)
        image = pdfium.PdfImage.new(doc)
        image.load_jpeg(str(path))
        image.set_matrix(pdfium.PdfMatrix().scale(*size))
        page.insert_obj(image)
        page.gen_content()
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


class TestImages(unittest.TestCase):
    def check(self, name, expected, mrz_type):
        path = DATA_DIR / name
        self.assertEqual(fast_mrz.get_details(path, ignore_parse=True), expected)
        details = fast_mrz.get_details(str(path))
        self.assertEqual(details["status"], "SUCCESS")
        self.assertEqual(details["mrz_type"], mrz_type)
        self.assertEqual(details["mrz_text"], expected)

    def test_td3(self):
        self.check("td3.jpg", TD3, "TD3")

    def test_td2(self):
        self.check("td2.jpg", TD2, "TD2")

    def test_td1(self):
        self.check("td1.jpg", TD1, "TD1")

    def test_mrva(self):
        self.check("mrva.jpg", MRVA, "MRVA")

    def test_mrvb(self):
        self.check("mrvb.jpg", MRVB, "MRVB")

    def test_passport_uk(self):
        self.check("passport_uk.jpg", UK, "TD3")

    def test_chinese_passports(self):
        # issue 19 of the old repo: a second line without "<" was discarded
        for name, expected in CHN.items():
            with self.subTest(name=name):
                self.check(name, expected, "TD3")
        details = fast_mrz.get_details(DATA_DIR / "chn_passport_scan.jpg")
        self.assertEqual(details["nationality_code"], "CHN")
        self.assertEqual(details["optional_data"], "LCOCKMNMNEPDA9")
        self.assertEqual(details["birth_date"], "1990-01-01")

    def test_thread_safety(self):
        names = ["td3.jpg", "td1.jpg", "passport_uk.jpg", "mrvb.jpg"] + list(CHN)
        expected = {n: fast_mrz.get_details(DATA_DIR / n, ignore_parse=True) for n in names}
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda n: (n, fast_mrz.get_details(DATA_DIR / n, ignore_parse=True)), names * 3))
        for name, text in results:
            self.assertEqual(text, expected[name], name)

    def test_batch(self):
        names = ["td3.jpg", "nomrz.jpg", "td1.jpg", "passport_uk.jpg"] + list(CHN)
        paths = [DATA_DIR / n for n in names] + ["does/not/exist.jpg"]
        texts = fast_mrz.get_details_batch(paths, ignore_parse=True)
        self.assertEqual(texts[:-1], [fast_mrz.get_details(p, ignore_parse=True) for p in paths[:-1]])
        self.assertEqual(texts[0], TD3)
        self.assertEqual(texts[1], "")
        self.assertEqual(texts[-1], "")
        details = fast_mrz.get_details_batch(paths, workers=2)
        self.assertEqual([d["status"] for d in details[:4]], ["SUCCESS", "FAILURE", "SUCCESS", "SUCCESS"])
        self.assertEqual(details[-1]["status"], "FAILURE")
        self.assertIn("not a valid image", details[-1]["status_message"])
        raw = [(DATA_DIR / "passport_uk.jpg").read_bytes()] * 3
        self.assertEqual(fast_mrz.get_details_batch(raw, input_type="bytes", ignore_parse=True, workers=1), [UK] * 3)
        self.assertEqual(fast_mrz.get_details_batch([]), [])

    def test_no_mrz(self):
        path = DATA_DIR / "nomrz.jpg"
        self.assertEqual(fast_mrz.get_details(path), {"status": "FAILURE", "status_message": "No MRZ detected"})
        self.assertEqual(fast_mrz.get_details(path, ignore_parse=True), "")

    def test_rotated(self):
        image = cv2.imread(str(DATA_DIR / "td3.jpg"))
        for code in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE):
            rotated = cv2.rotate(image, code)
            self.assertEqual(fast_mrz.get_details(rotated, input_type="numpy", ignore_parse=True), TD3)

    def test_skewed(self):
        image = cv2.imread(str(DATA_DIR / "passport_uk.jpg"))
        h, w = image.shape[:2]
        for angle in (-25, 8, 40):
            m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 0.7)
            skewed = cv2.warpAffine(image, m, (w, h), borderValue=(90, 90, 90))
            self.assertEqual(fast_mrz.get_details(skewed, input_type="numpy", ignore_parse=True), UK)

    def test_low_resolution(self):
        image = cv2.imread(str(DATA_DIR / "td3.jpg"))
        small = cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        self.assertEqual(fast_mrz.get_details(small, input_type="numpy", ignore_parse=True), TD3)

    def test_input_types(self):
        path = DATA_DIR / "passport_uk.jpg"
        raw = path.read_bytes()
        b64 = base64.b64encode(raw).decode()
        self.assertEqual(fast_mrz.get_details(b64, input_type="base64", ignore_parse=True), UK)
        self.assertEqual(fast_mrz.get_details("data:image/jpeg;base64," + b64, input_type="base64", ignore_parse=True), UK)
        self.assertEqual(fast_mrz.get_details(raw, input_type="bytes", ignore_parse=True), UK)
        gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        self.assertEqual(fast_mrz.get_details(gray, input_type="numpy", ignore_parse=True), UK)

    def test_pdf_without_pypdfium2(self):
        # pypdfium2 is a dependency; if it is missing anyway, PDF input raises a ValueError that says how to install it
        with mock.patch.dict("sys.modules", {"pypdfium2": None}):
            with self.assertRaisesRegex(ValueError, r"pip install pypdfium2"):
                fast_mrz.get_details(b"%PDF-1.4", input_type="pdf")
            result = fast_mrz.get_details_batch([b"%PDF-1.4"], input_type="pdf", workers=1)[0]
            self.assertEqual(result["status"], "FAILURE")

    def test_pdf_input(self):
        pdf = make_pdf(DATA_DIR / "passport_uk.jpg")
        self.assertEqual(fast_mrz.get_details(pdf, input_type="pdf", ignore_parse=True), UK)
        self.assertEqual(fast_mrz.get_details(bytearray(pdf), input_type="pdf", ignore_parse=True), UK)
        with self.assertRaises(ValueError):
            fast_mrz.get_details(b"not a pdf", input_type="pdf")

    def test_pdf_path(self):
        fd, path = tempfile.mkstemp(suffix=".pdf")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(make_pdf(DATA_DIR / "td1.jpg"))
            self.assertEqual(fast_mrz.get_details(path, input_type="pdf", ignore_parse=True), TD1)
            self.assertEqual(fast_mrz.get_details(Path(path), input_type="pdf", ignore_parse=True), TD1)
        finally:
            os.remove(path)

    def test_pdf_max_pages(self):
        # only the first 10 pages are read: an MRZ on page 11 is not found
        pdf = make_pdf(*([DATA_DIR / "nomrz.jpg"] * 9 + [DATA_DIR / "passport_uk.jpg"]))
        self.assertEqual(fast_mrz.get_details(pdf, input_type="pdf")["status"], "FAILURE")

    def test_pdf_threads(self):
        # PDFium is not thread-safe: rendering is serialised by a lock, so parallel PDF reads must all succeed
        names = ["passport_uk.jpg", "td1.jpg", "td3.jpg", "chn_passport_scan.jpg"]
        expected = [UK, TD1, TD3, CHN["chn_passport_scan.jpg"]]
        pdfs = [make_pdf(DATA_DIR / n) for n in names] * 3
        results = fast_mrz.get_details_batch(pdfs, input_type="pdf", ignore_parse=True, workers=8)
        self.assertEqual(results, expected * 3)

    def test_invalid_input(self):
        with self.assertRaises(ValueError):
            fast_mrz.get_details("does/not/exist.jpg")
        with self.assertRaises(ValueError):
            fast_mrz.get_details("not an array", input_type="numpy")
        with self.assertRaises(ValueError):
            fast_mrz.get_details(b"garbage", input_type="bytes")
        with self.assertRaises(ValueError):
            fast_mrz.get_details("x", input_type="unknown")

    def test_blank_image(self):
        blank = np.full((600, 900, 3), 255, np.uint8)
        self.assertEqual(fast_mrz.get_details(blank, input_type="numpy")["status_message"], "No MRZ detected")

    def test_get_mrz_image(self):
        strips = fast_mrz.get_mrz_image(DATA_DIR / "td1.jpg")
        self.assertEqual(strips.shape, (96, 640))
        self.assertIsNone(fast_mrz.get_mrz_image(DATA_DIR / "nomrz.jpg"))


class TestRead(unittest.TestCase):
    def assertQuadsClose(self, a, b, tol):
        for qa, qb in zip(a, b):
            for pa, pb in zip(qa, qb):
                self.assertLessEqual(float(np.hypot(pa[0] - pb[0], pa[1] - pb[1])), tol)

    def test_read(self):
        res = fast_mrz.read(DATA_DIR / "td1.jpg")
        self.assertIsInstance(res, MRZReading)
        self.assertEqual(res.mrz_type, "TD1")
        self.assertEqual(res.lines, tuple(TD1.split("\n")))
        self.assertEqual(res.text, TD1)
        h, w = cv2.imread(str(DATA_DIR / "td1.jpg")).shape[:2]
        self.assertEqual(res.image_size, (w, h))
        self.assertIsNone(res.page)
        self.assertEqual(len(res.quads), 3)
        self.assertEqual(len(res.text_quads), 3)
        self.assertEqual(len(res.line_confidences), 3)
        self.assertTrue(all(0.0 <= c <= 1.0 for c in res.line_confidences))
        self.assertAlmostEqual(res.confidence, float(np.mean(res.line_confidences)))
        for quad in res.quads:
            self.assertEqual(len(quad), 4)
            tl, tr, _, bl = quad
            self.assertLess(tl[0], tr[0])    # upright document: TL left of TR, above BL
            self.assertLess(tl[1], bl[1])
        # top line first
        self.assertLess(res.quads[0][0][1], res.quads[1][0][1])
        self.assertLess(res.quads[1][0][1], res.quads[2][0][1])
        self.assertFalse(hasattr(res, "edits"))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            res.mrz_type = "TD3"

    def test_read_matches_get_details(self):
        for name in ["td3.jpg", "td2.jpg", "mrvb.jpg", "passport_uk.jpg"]:
            with self.subTest(name=name):
                self.assertEqual(fast_mrz.read(DATA_DIR / name).text,
                                 fast_mrz.get_details(DATA_DIR / name, ignore_parse=True))

    def test_read_no_mrz(self):
        self.assertIsNone(fast_mrz.read(DATA_DIR / "nomrz.jpg"))

    def test_read_text_not_supported(self):
        with self.assertRaises(ValueError):
            fast_mrz.read(TD3, input_type="text")
        with self.assertRaises(ValueError):
            fast_mrz.get_mrz_image(TD3, input_type="text")

    def test_to_dict(self):
        res = fast_mrz.read(DATA_DIR / "td3.jpg")
        data = json.loads(json.dumps(res.to_dict()))
        self.assertEqual(data["lines"], list(res.lines))
        self.assertEqual(data["mrz_type"], "TD3")
        self.assertEqual(len(data["quads"]), 2)
        self.assertEqual(data["quads"][0], [list(p) for p in res.quads[0]])
        self.assertEqual(data["image_size"], list(res.image_size))
        self.assertIsNone(data["page"])
        self.assertNotIn("edits", data)

    def test_upside_down(self):
        image = cv2.imread(str(DATA_DIR / "td3.jpg"))
        h, w = image.shape[:2]
        upright = fast_mrz.read(image, input_type="numpy")
        flipped = cv2.rotate(image, cv2.ROTATE_180)
        res = fast_mrz.read(flipped, input_type="numpy")
        self.assertEqual(res.lines, upright.lines)
        # corners and line order follow the text: TL is right of TR, the top line is lower
        for quad in res.quads:
            self.assertGreater(quad[0][0], quad[1][0])
            self.assertGreater(quad[0][1], quad[3][1])
        self.assertGreater(res.quads[0][0][1], res.quads[1][0][1])
        # the public quads are usable as they are: a plain perspective warp reads the text
        gray = cv2.cvtColor(flipped, cv2.COLOR_BGR2GRAY)
        texts = [t for t, _, _ in fast_mrz.recognizer([warp_line(gray, q, LINE_W, LINE_H) for q in res.quads])]
        self.assertEqual(tuple(texts), res.lines)
        # and map back onto the upright reading
        back = [[(w - 1 - x, h - 1 - y) for x, y in q] for q in res.text_quads]
        self.assertQuadsClose(back, upright.text_quads, 3.0)
        self.assertAlmostEqual(res.char_pitch_px / upright.char_pitch_px, 1.0, delta=0.01)

    def test_rotated_90(self):
        image = cv2.imread(str(DATA_DIR / "passport_uk.jpg"))
        h = image.shape[0]
        upright = fast_mrz.read(image, input_type="numpy")
        res = fast_mrz.read(cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE), input_type="numpy")
        self.assertEqual(res.lines, upright.lines)
        self.assertEqual(res.image_size, upright.image_size[::-1])
        for quad in res.quads:
            self.assertLess(quad[0][1], quad[1][1])    # text runs downwards
        back = [[(y, h - 1 - x) for x, y in q] for q in res.text_quads]
        self.assertQuadsClose(back, upright.text_quads, 3.0)

    def test_text_quads_are_tight(self):
        for name in ["td3.jpg", "td1.jpg", "passport_uk.jpg"]:
            with self.subTest(name=name):
                res = fast_mrz.read(DATA_DIR / name)
                self.assertIsNotNone(res.char_pitch_px)
                for quad, tight, line in zip(res.quads, res.text_quads, res.lines):
                    self.assertIsNotNone(tight)
                    poly = np.float32(quad)
                    for p in tight:
                        self.assertGreaterEqual(cv2.pointPolygonTest(poly, (float(p[0]), float(p[1])), True), -1.0)
                    tight_w = np.hypot(tight[1][0] - tight[0][0], tight[1][1] - tight[0][1])
                    padded_w = np.hypot(quad[1][0] - quad[0][0], quad[1][1] - quad[0][1])
                    self.assertLess(tight_w, padded_w)
                    # the ink spans about len(line) characters
                    self.assertAlmostEqual(tight_w / res.char_pitch_px, len(line), delta=1.0)

    def test_char_pitch_scales_with_image(self):
        image = cv2.imread(str(DATA_DIR / "td3.jpg"))
        full = fast_mrz.read(image, input_type="numpy").char_pitch_px
        half = fast_mrz.read(cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA),
                             input_type="numpy").char_pitch_px
        self.assertAlmostEqual(half / full, 0.5, delta=0.01)

    def test_read_pdf(self):
        res = fast_mrz.read(make_pdf(DATA_DIR / "passport_uk.jpg"), input_type="pdf")
        self.assertEqual(res.text, UK)
        self.assertEqual(res.page, 1)
        # coordinates refer to the page rendered at 200 dpi
        w, h = res.image_size
        self.assertAlmostEqual(w, 600 * 200 / 72, delta=1)
        self.assertAlmostEqual(h, 420 * 200 / 72, delta=1)
        for quad in res.quads:
            for x, y in quad:
                self.assertTrue(0 <= x <= w and 0 <= y <= h)

    def test_partial_measurement_failure(self):
        real = detector.measure_line
        calls = []

        def first_line_fails(gray, quad, n_chars, flip=False):
            calls.append(n_chars)
            return (None, None) if len(calls) == 1 else real(gray, quad, n_chars, flip=flip)

        expected = fast_mrz.read(DATA_DIR / "td1.jpg")
        with mock.patch("fastmrz.fastmrz.measure_line", side_effect=first_line_fails):
            res = fast_mrz.read(DATA_DIR / "td1.jpg")
        self.assertIsNone(res.text_quads[0])
        self.assertEqual(res.text_quads[1:], expected.text_quads[1:])
        self.assertEqual(res.quads, expected.quads)    # padded quads are always there
        self.assertIsNotNone(res.char_pitch_px)        # from the lines that were measured
        self.assertAlmostEqual(res.char_pitch_px / expected.char_pitch_px, 1.0, delta=0.01)
        data = json.loads(json.dumps(res.to_dict()))
        self.assertIsNone(data["text_quads"][0])
        self.assertIsNotNone(data["text_quads"][1])

    def test_total_measurement_failure(self):
        with mock.patch("fastmrz.fastmrz.measure_line", return_value=(None, None)):
            res = fast_mrz.read(DATA_DIR / "td3.jpg")
        self.assertEqual(res.text, TD3)
        self.assertEqual(res.text_quads, (None, None))
        self.assertIsNone(res.char_pitch_px)
        self.assertEqual(len(res.quads), 2)
        data = json.loads(json.dumps(res.to_dict()))
        self.assertEqual(data["text_quads"], [None, None])
        self.assertIsNone(data["char_pitch_px"])

    def test_mask_and_reread(self):
        # an upright TD3 and an upside-down TD1 side by side on one page
        td3 = cv2.imread(str(DATA_DIR / "td3.jpg"))
        td1 = cv2.rotate(cv2.imread(str(DATA_DIR / "td1.jpg")), cv2.ROTATE_180)
        h = max(td3.shape[0], td1.shape[0])
        page = np.full((h, td3.shape[1] + td1.shape[1] + 40, 3), 255, np.uint8)
        page[:td3.shape[0], :td3.shape[1]] = td3
        page[:td1.shape[0], td3.shape[1] + 40:] = td1
        found = []
        for _ in range(4):    # bounded: a regression must not loop forever
            res = fast_mrz.read(page, input_type="numpy")
            if res is None:
                break
            found.append(res.text)
            for quad in res.quads:
                cv2.fillPoly(page, [np.int32(np.round(quad))], (255, 255, 255))
        self.assertCountEqual(found, [TD3, TD1])    # each exactly once, in either order
        self.assertIsNone(fast_mrz.read(page, input_type="numpy"))

    def test_reading_details_matches_get_details(self):
        for name in ["td3.jpg", "td1.jpg", "passport_uk.jpg"]:
            with self.subTest(name=name):
                reading = fast_mrz.read(DATA_DIR / name)
                self.assertIsNotNone(reading)
                self.assertEqual(reading.details(), fast_mrz.get_details(DATA_DIR / name))
                self.assertEqual(
                    reading.details(include_checkdigit=False),
                    fast_mrz.get_details(DATA_DIR / name, include_checkdigit=False),
                )

    def test_reuse_reading_runs_search_once_and_matches_exactly(self):
        for name in ["td3.jpg", "passport_uk.jpg", "td1.jpg"]:
            with self.subTest(name=name):
                path = DATA_DIR / name
                expected_strip = fast_mrz.get_mrz_image(path)
                expected_face = fast_mrz.get_face_image(path)
                with mock.patch.object(fast_mrz, "_read", wraps=fast_mrz._read) as read_spy:
                    reading = fast_mrz.read(path)
                    details = reading.details()
                    strip = fast_mrz.get_mrz_image(path, reading=reading)
                    face = fast_mrz.get_face_image(path, reading=reading)
                self.assertEqual(read_spy.call_count, 1)
                self.assertEqual(details, fast_mrz.get_details(path))
                self.assertTrue(np.array_equal(strip, expected_strip))
                if expected_face is None:
                    self.assertIsNone(face)
                else:
                    self.assertTrue(np.array_equal(face, expected_face))

        # upside-down (flipped MRZ) produces bit-identical arrays with reading=
        rotated = cv2.rotate(cv2.imread(str(DATA_DIR / "td3.jpg")), cv2.ROTATE_180)
        expected_rot_strip = fast_mrz.get_mrz_image(rotated, input_type="numpy")
        expected_rot_face = fast_mrz.get_face_image(rotated, input_type="numpy")
        with mock.patch.object(fast_mrz, "_read", wraps=fast_mrz._read) as read_spy:
            rot_reading = fast_mrz.read(rotated, input_type="numpy")
            rot_strip = fast_mrz.get_mrz_image(rotated, input_type="numpy", reading=rot_reading)
            rot_face = fast_mrz.get_face_image(rotated, input_type="numpy", reading=rot_reading)
        self.assertEqual(read_spy.call_count, 1)
        self.assertTrue(np.array_equal(rot_strip, expected_rot_strip))
        self.assertTrue(np.array_equal(rot_face, expected_rot_face))

    def test_reuse_reading_pdf_renders_recorded_page(self):
        pdf = make_pdf(DATA_DIR / "passport_uk.jpg")
        expected_strip = fast_mrz.get_mrz_image(pdf, input_type="pdf")
        expected_face = fast_mrz.get_face_image(pdf, input_type="pdf")
        with (
            mock.patch.object(fast_mrz, "_read", wraps=fast_mrz._read) as read_spy,
            mock.patch.object(fast_mrz, "_load_pdf_page", wraps=fast_mrz._load_pdf_page) as page_spy,
        ):
            reading = fast_mrz.read(pdf, input_type="pdf")
            self.assertEqual(reading.page, 1)
            calls_after_read = read_spy.call_count
            self.assertGreaterEqual(calls_after_read, 1)
            strip = fast_mrz.get_mrz_image(pdf, input_type="pdf", reading=reading)
            face = fast_mrz.get_face_image(pdf, input_type="pdf", reading=reading)
        self.assertEqual(read_spy.call_count, calls_after_read)
        self.assertEqual([c.args[1] for c in page_spy.call_args_list], [1, 1])
        self.assertTrue(np.array_equal(strip, expected_strip))
        self.assertIsNotNone(face)
        self.assertEqual(face.shape, expected_face.shape)
        self.assertLessEqual(int(np.abs(face.astype(np.int16) - expected_face.astype(np.int16)).max()), 2)

    def test_reuse_reading_rejects_mismatched_image_size_or_invalid_pdf_page(self):
        td3_reading = fast_mrz.read(DATA_DIR / "td3.jpg")
        wrong_image = np.full((120, 160, 3), 255, np.uint8)
        with self.assertRaises(ValueError):
            fast_mrz.get_mrz_image(wrong_image, input_type="numpy", reading=td3_reading)
        with self.assertRaises(ValueError):
            fast_mrz.get_face_image(wrong_image, input_type="numpy", reading=td3_reading)
        pdf = make_pdf(DATA_DIR / "passport_uk.jpg")
        with self.assertRaises(ValueError):
            fast_mrz.get_mrz_image(pdf, input_type="pdf", reading=td3_reading)    # page is None
        with self.assertRaises(ValueError):
            fast_mrz.get_face_image(TD3, input_type="text", reading=td3_reading)

    def test_manual_mrz_reading_without_crop_quads_still_works(self):
        res = fast_mrz.read(DATA_DIR / "td3.jpg")
        plain = MRZReading(
            mrz_type=res.mrz_type,
            lines=res.lines,
            quads=res.quads,
            text_quads=res.text_quads,
            char_pitch_px=res.char_pitch_px,
            confidence=res.confidence,
            line_confidences=res.line_confidences,
            image_size=res.image_size,
            page=res.page,
        )
        strip = fast_mrz.get_mrz_image(DATA_DIR / "td3.jpg", reading=plain)
        face = fast_mrz.get_face_image(DATA_DIR / "td3.jpg", reading=plain)
        self.assertEqual(strip.shape, (64, 640))
        self.assertIsNotNone(face)


class TestMeasureLine(unittest.TestCase):
    N = 10
    W = int(24 * N * 1.15)
    H = 40

    def setUp(self):
        self.quad = np.float32([[0, 0], [self.W, 0], [self.W, self.H], [0, self.H]])

    def glyphs(self, top, bottom):
        image = np.full((self.H, self.W), 255, np.uint8)
        for x in range(8, self.W - 20, 24):
            image[top:bottom, x:x + 9] = 0    # glyph-like ink share (sample MRZ lines: 19-40%)
        return image

    def test_ink_below_centre(self):
        # regression: ink starting one row below the strip centre gave a zero-height quad
        tight, pitch = measure_line(self.glyphs(self.H // 2 + 1, self.H - 6), self.quad, self.N)
        self.assertIsNotNone(tight)
        self.assertIsNotNone(pitch)
        height = float(np.linalg.norm(tight[3] - tight[0]))
        self.assertGreaterEqual(height, 0.25 * self.H)
        self.assertAlmostEqual(float(tight[0][1]), self.H // 2 + 1, delta=1.5)
        self.assertAlmostEqual(float(tight[3][1]), self.H - 6, delta=1.5)

    def test_centred_glyphs(self):
        tight, pitch = measure_line(self.glyphs(8, 32), self.quad, self.N)
        self.assertIsNotNone(tight)
        self.assertGreater(float(np.linalg.norm(tight[3] - tight[0])), 20)

    def test_uniform_strips_rejected(self):
        for value in (0, 128, 255):
            with self.subTest(value=value):
                strip = np.full((self.H, self.W), value, np.uint8)
                self.assertEqual(measure_line(strip, self.quad, self.N), (None, None))

    def test_mostly_dark_strip_rejected(self):
        strip = np.zeros((self.H, self.W), np.uint8)
        strip[:, ::24] = 255    # a few light columns: contrast, but no text
        self.assertEqual(measure_line(strip, self.quad, self.N), (None, None))

    def test_thin_rule_rejected(self):
        # a one-pixel horizontal line has width but not the height of glyphs
        strip = np.full((self.H, self.W), 255, np.uint8)
        strip[self.H // 2, 8:self.W - 8] = 0
        self.assertEqual(measure_line(strip, self.quad, self.N), (None, None))


class TestDeprecation(unittest.TestCase):
    def test_tesseract_arguments_warn(self):
        for kwargs in ({"tesseract_path": "/usr/bin/tesseract"}, {"tessdata_path": "tessdata"}):
            with self.subTest(**kwargs), warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                reader = FastMRZ(**kwargs)
                self.assertTrue(any(issubclass(w.category, FutureWarning) and "deprecated" in str(w.message)
                                    for w in caught))
                self.assertEqual(reader.get_details(UK, input_type="text")["status"], "SUCCESS")

    def test_no_warning_by_default(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            FastMRZ()
        self.assertFalse([w for w in caught if issubclass(w.category, FutureWarning)])


class TestParser(unittest.TestCase):
    def test_issuer_matches_nationality(self):
        # "USA" misread as "UGA" (also a real code) is repaired when the recogniser saw "S" as possible
        line1, line2 = "P<UGASALAZAR<<LISBETH<CECILIA<<<<<<<<<<<<<<<", "5342440374USA8405184F2509149115915648<706272"
        probs = [[[0.0] * 37 for _ in line] for line in (line1, line2)]
        for ln, text in enumerate((line1, line2)):
            for i, ch in enumerate(text):
                probs[ln][i][parser.CHARSET.index(ch)] = 0.9
        probs[0][3][parser.CHARSET.index("S")] = 0.08
        _, lines, _ = parser.repair([line1, line2], probs)
        self.assertEqual(lines[0][:5], "P<USA")
        # without any support from the recogniser the read is kept
        probs[0][3][parser.CHARSET.index("S")] = 0.0
        _, lines, _ = parser.repair([line1, line2], probs)
        self.assertEqual(lines[0][:5], "P<UGA")

    def test_chinese_text_without_filler(self):
        for text in CHN.values():
            with self.subTest(text=text):
                self.assertEqual(fast_mrz.get_details(text, input_type="text")["status"], "SUCCESS")

    def test_check_digit(self):
        self.assertEqual(parser.check_digit("L898902C3"), "6")
        self.assertEqual(parser.check_digit("740812"), "2")
        self.assertEqual(parser.check_digit("<<<<<<<<<<<<<<"), "0")

    def test_td3_fields(self):
        d = fast_mrz.get_details(TD3, input_type="text")
        self.assertEqual(d["status"], "SUCCESS")
        self.assertEqual(
            (d["mrz_type"], d["document_code"], d["issuer_code"], d["surname"], d["given_name"]),
            ("TD3", "P", "UTO", "ERIKSSON", "ANNA MARIA"))
        self.assertEqual((d["document_number"], d["nationality_code"], d["sex"]), ("L898902C3", "UTO", "F"))
        self.assertEqual((d["birth_date"], d["expiry_date"]), ("1974-08-12", "2012-04-15"))
        self.assertEqual((d["optional_data"], d["final_checkdigit"]), ("ZE184226B", "0"))

    def test_td1_fields(self):
        d = fast_mrz.get_details(TD1, input_type="text")
        self.assertEqual(d["status"], "SUCCESS")
        self.assertEqual((d["mrz_type"], d["document_number"], d["surname"], d["given_name"]),
                         ("TD1", "D23145890", "ERIKSSON", "ANNA MARIA"))
        self.assertEqual((d["birth_date"], d["expiry_date"], d["nationality_code"]),
                         ("1974-08-12", "2012-04-15", "UTO"))

    def test_other_types(self):
        for text, mrz_type in ((TD2, "TD2"), (MRVA, "MRVA"), (MRVB, "MRVB")):
            d = fast_mrz.get_details(text, input_type="text")
            self.assertEqual((d["status"], d["mrz_type"]), ("SUCCESS", mrz_type))

    def test_include_checkdigit(self):
        d = fast_mrz.get_details(TD3, input_type="text", include_checkdigit=False)
        self.assertFalse([k for k in d if k.endswith("checkdigit")])

    def test_text_is_cleaned(self):
        messy = "P<UTOERIKSSON<<ANNA<MARIA<<< <<<<<<<<<  <<<<<<<\n\nL898902C36UTO7408122F1204159ZE184226B<<<<<10\n"
        self.assertEqual(fast_mrz.get_details(messy, input_type="text", ignore_parse=True), TD3)

    def test_empty_optional_data_checkdigit(self):
        # issue 17: a filler is a valid optional data check digit when the field is empty
        line2 = "7077979792GBR9505209M1704224<<<<<<<<<<<<<<<"
        line2 += parser.check_digit(line2[0:10] + line2[13:20] + line2[21:43])
        d = fast_mrz.get_details("P<GBRPUDARSAN<<HENERT<<<<<<<<<<<<<<<<<<<<<<<\n" + line2, input_type="text")
        self.assertEqual(d["status"], "SUCCESS")

    def test_second_line_without_filler(self):
        # issue 19: e.g. Chinese passports have no '<' in the second line
        line2 = "E12345678"
        line2 += parser.check_digit(line2) + "CHN940420" + parser.check_digit("940420") + "M271101"
        line2 += parser.check_digit("271101") + "MHLPHNPOLNNHA9"
        line2 += parser.check_digit("MHLPHNPOLNNHA9")
        line2 += parser.check_digit(line2[0:10] + line2[13:20] + line2[21:43])
        d = fast_mrz.get_details("POCHNZHANG<<SAN<<<<<<<<<<<<<<<<<<<<<<<<<<<<<\n" + line2, input_type="text")
        self.assertEqual((d["status"], d["optional_data"]), ("SUCCESS", "MHLPHNPOLNNHA9"))

    def test_long_td1_document_number(self):
        number = "D2314589071234"
        line1 = "I<UTO" + number[:9] + "<" + number[9:] + parser.check_digit(number)
        line1 = line1.ljust(30, "<")
        line2 = "7408122F1204159UTO<<<<<<<<<<<"
        line2 += parser.check_digit(line1[5:30] + line2[0:7] + line2[8:15] + line2[18:29])
        d = fast_mrz.get_details("\n".join([line1, line2, "ERIKSSON<<ANNA<MARIA<<<<<<<<<<"]), input_type="text")
        self.assertEqual((d["status"], d["document_number"]), ("SUCCESS", number))

    def test_single_name(self):
        d = fast_mrz.get_details(
            "P<GBRPUDARSAN".ljust(44, "<") + "\n7077979792GBR9505209M1704224<<<<<<<<<<<<<<00",
            input_type="text")
        self.assertEqual((d["status"], d["surname"], d["given_name"]), ("SUCCESS", "PUDARSAN", ""))

    def test_invalid_date_does_not_raise(self):
        line2 = "7077979792GBR9513209M1704224<<<<<<<<<<<<<<00"
        d = fast_mrz.get_details("P<GBRPUDARSAN<<HENERT<<<<<<<<<<<<<<<<<<<<<<<\n" + line2, input_type="text")
        self.assertEqual(d["status"], "FAILURE")

    def test_failures(self):
        self.assertEqual(fast_mrz.get_details("", input_type="text")["status_message"], "No MRZ detected")
        self.assertEqual(fast_mrz.get_details("HELLO\nWORLD", input_type="text")["status_message"], "Invalid MRZ format")
        bad = UK[:-1] + "1"
        self.assertEqual(fast_mrz.get_details(bad, input_type="text")["status_message"], "Final checksum is not matching")

    def test_validate_mrz(self):
        self.assertEqual(fast_mrz.validate_mrz(UK), {"is_valid": True, "status_message": "The given mrz is valid"})
        self.assertFalse(fast_mrz.validate_mrz(UK[:-1] + "1")["is_valid"])
        self.assertFalse(fast_mrz.validate_mrz("INVALIDTEXT<<HENERT<<<<\n7077979792GBR9505209M1704224<<<<<<<<<<<<<<00")["is_valid"])

    def test_repair_uses_alternatives(self):
        lines = UK.split("\n")
        probs = []
        for ln in lines:
            row = []
            for ch in ln:
                p = [0.0] * len(parser.CHARSET)
                p[parser.CHARSET.index(ch)] = 1.0
                row.append(p)
            probs.append(row)
        # the recogniser hesitated between 5 and 6 and picked the wrong one
        broken = list(lines[1])
        broken[16] = "6"
        probs[1][16] = [0.0] * len(parser.CHARSET)
        probs[1][16][parser.CHARSET.index("6")] = 0.6
        probs[1][16][parser.CHARSET.index("5")] = 0.4
        mrz_type, fixed, _ = parser.repair([lines[0], "".join(broken)], probs)
        self.assertEqual((mrz_type, fixed), ("TD3", lines))
        # a filler the recogniser dropped is restored
        mrz_type, fixed, _ = parser.repair([lines[0][:-2], lines[1]], [probs[0][:-2], probs[1]])
        self.assertEqual((mrz_type, fixed), ("TD3", lines))



def _onehot_probs(lines):
    probs = []
    for ln in lines:
        row = []
        for ch in ln:
            p = [0.0] * len(parser.CHARSET)
            p[parser.CHARSET.index(ch)] = 1.0
            row.append(p)
        probs.append(row)
    return probs


def _hesitate(probs, ln, i, read, alt, p_read=0.6, p_alt=0.4):
    """The recogniser picked ``read`` at (ln, i) but also saw ``alt`` as possible."""
    probs[ln][i] = [0.0] * len(parser.CHARSET)
    probs[ln][i][parser.CHARSET.index(read)] = p_read
    probs[ln][i][parser.CHARSET.index(alt)] = p_alt


class _MisreadRecognizer:
    """Wraps the real recogniser and misreads one character of one known line.

    ``conf`` overrides the confidence of the misread line; ``active`` (a callable)
    limits the misread to some calls. ``hits`` counts the misreads made.
    """

    def __init__(self, inner, line, pos, read, alt, conf=None, active=None):
        self.inner, self.line, self.pos, self.read, self.alt = inner, line, pos, read, alt
        self.conf, self.active, self.hits = conf, active, 0

    def __call__(self, strips):
        out = []
        for text, probs, conf in self.inner(strips):
            if text == self.line and (self.active is None or self.active()):
                text = text[:self.pos] + self.read + text[self.pos + 1:]
                probs = [list(p) for p in probs]
                _hesitate([probs], 0, self.pos, self.read, self.alt)
                if self.conf is not None:
                    conf = self.conf
                self.hits += 1
            out.append((text, probs, conf))
        return out


class TestStrict(unittest.TestCase):
    UK_LINES = UK.split("\n")

    def test_repair_strict_keeps_misread(self):
        probs = _onehot_probs(self.UK_LINES)
        broken = self.UK_LINES[1][:16] + "6" + self.UK_LINES[1][17:]    # birth date 950520 read as 960520
        _hesitate(probs, 1, 16, "6", "5")
        _, fixed, _ = parser.repair([self.UK_LINES[0], broken], probs)
        self.assertEqual(fixed, self.UK_LINES)
        mrz_type, kept, _ = parser.repair([self.UK_LINES[0], broken], probs, strict=True)
        self.assertEqual((mrz_type, kept), ("TD3", [self.UK_LINES[0], broken]))
        result = parser.parse(kept)
        self.assertEqual(result["status"], "FAILURE")
        self.assertEqual(result["status_message"], "Date of birth checksum is not matching")

    def test_repair_strict_keeps_check_digit(self):
        # the check digit itself was misread: only the last-resort step could change it
        probs = _onehot_probs(self.UK_LINES)
        broken = self.UK_LINES[1][:19] + "8" + self.UK_LINES[1][20:]
        _hesitate(probs, 1, 19, "8", self.UK_LINES[1][19], p_read=0.9, p_alt=0.02)
        self.assertEqual(parser.repair([self.UK_LINES[0], broken], probs)[1], self.UK_LINES)
        self.assertEqual(parser.repair([self.UK_LINES[0], broken], probs, strict=True)[1],
                         [self.UK_LINES[0], broken])

    def test_repair_strict_keeps_issuer(self):
        line1, line2 = "P<UGASALAZAR<<LISBETH<CECILIA<<<<<<<<<<<<<<<", "5342440374USA8405184F2509149115915648<706272"
        probs = _onehot_probs([line1, line2])
        _hesitate(probs, 0, 3, "G", "S", p_read=0.9, p_alt=0.08)
        self.assertEqual(parser.repair([line1, line2], probs)[1][0][:5], "P<USA")
        self.assertEqual(parser.repair([line1, line2], probs, strict=True)[1][0][:5], "P<UGA")

    def test_repair_strict_still_enforces_structure(self):
        # character classes and line length are format rules, not guesses: they still apply
        probs = _onehot_probs(self.UK_LINES)
        broken = self.UK_LINES[1][:16] + "O" + self.UK_LINES[1][17:]    # letter O in a date
        _hesitate(probs, 1, 16, "O", "5")
        short = self.UK_LINES[0][:-2]    # two trailing fillers dropped
        mrz_type, kept, _ = parser.repair([short, broken], [probs[0][:-2], probs[1]], strict=True)
        self.assertEqual((mrz_type, kept), ("TD3", self.UK_LINES))

    def test_images_unchanged(self):
        # none of the sample images needs a repair, so strict mode reads them all the same
        images = sorted(p for p in DATA_DIR.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
        self.assertGreater(len(images), 10)
        for path in images:
            with self.subTest(name=path.name):
                self.assertEqual(fast_mrz.get_details(path, strict=True), fast_mrz.get_details(path))
        self.assertEqual(fast_mrz.get_details(DATA_DIR / "nomrz.jpg", strict=True)["status_message"],
                         "No MRZ detected")

    def test_text_input_ignores_strict(self):
        self.assertEqual(fast_mrz.get_details(UK, input_type="text", strict=True),
                         fast_mrz.get_details(UK, input_type="text"))

    def test_image_misread(self):
        image = DATA_DIR / "passport_uk.jpg"
        fm = FastMRZ()
        fm.recognizer = misread = _MisreadRecognizer(fm.recognizer, self.UK_LINES[1], 16, "6", "5")
        repaired = fm.get_details(image)
        self.assertGreater(misread.hits, 0)
        self.assertEqual(repaired["status"], "SUCCESS")
        self.assertEqual(repaired["birth_date"], fast_mrz.get_details(image)["birth_date"])

        strict = fm.get_details(image, strict=True)
        self.assertEqual(strict["status"], "FAILURE")
        self.assertEqual(strict["status_message"], "Date of birth checksum is not matching")
        self.assertEqual(fm.get_details(image, ignore_parse=True, strict=True).split("\n")[1][16], "6")
        self.assertEqual(fm.read(image, strict=True).lines[1][16], "6")
        self.assertEqual(fm.read(image).lines[1][16], "5")
        self.assertEqual(fm.get_details_batch([image], strict=True, workers=1), [strict])
        self.assertIsNotNone(fm.get_mrz_image(image, strict=True))

    def test_image_misread_low_confidence(self):
        # a real MRZ read with low confidence: strict mode names the failing check
        # instead of reporting "No MRZ detected"
        image = DATA_DIR / "passport_uk.jpg"
        fm = FastMRZ()
        fm.recognizer = misread = _MisreadRecognizer(fm.recognizer, self.UK_LINES[1], 16, "6", "5", conf=0.5)
        self.assertEqual(fm.get_details(image)["status"], "SUCCESS")
        strict = fm.get_details(image, strict=True)
        self.assertGreater(misread.hits, 0)
        self.assertEqual(strict["status"], "FAILURE")
        self.assertEqual(strict["status_message"], "Date of birth checksum is not matching")

    def test_image_misread_first_stage_only(self):
        # the first detector setting misreads, a later one reads correctly: strict mode
        # keeps searching instead of settling for the failing read. Stages are counted by the
        # calls to find_candidates, which FastMRZ._read makes once per detector setting.
        image = DATA_DIR / "passport_uk.jpg"
        stage = [0]
        real_find = fastmrz_module.find_candidates

        def counting_find(*args, **kwargs):
            stage[0] += 1
            return real_find(*args, **kwargs)

        fm = FastMRZ()
        fm.recognizer = misread = _MisreadRecognizer(fm.recognizer, self.UK_LINES[1], 16, "6", "5",
                                                     active=lambda: stage[0] == 1)
        with mock.patch.object(fastmrz_module, "find_candidates", counting_find):
            result = fm.get_details(image, strict=True)
        self.assertGreater(misread.hits, 0)
        self.assertGreater(stage[0], 1)
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(result["birth_date"], fast_mrz.get_details(image)["birth_date"])



class TestCheckStatus(unittest.TestCase):
    CHECKS = {
        "TD3": ["document_number", "birth_date", "expiry_date", "optional_data", "final"],
        "TD2": ["document_number", "birth_date", "expiry_date", "final"],
        "TD1": ["document_number", "birth_date", "expiry_date", "final"],
        "MRVA": ["document_number", "birth_date", "expiry_date"],
        "MRVB": ["document_number", "birth_date", "expiry_date"],
    }
    TEXTS = {"TD3": TD3, "TD2": TD2, "TD1": TD1, "MRVA": MRVA, "MRVB": MRVB}
    # (line, position) of each check digit
    DIGITS = {
        "TD3": {"document_number": (1, 9), "birth_date": (1, 19), "expiry_date": (1, 27), "optional_data": (1, 42)},
        "TD2": {"document_number": (1, 9), "birth_date": (1, 19), "expiry_date": (1, 27)},
        "TD1": {"document_number": (0, 14), "birth_date": (1, 6), "expiry_date": (1, 14)},
        "MRVA": {"document_number": (1, 9), "birth_date": (1, 19), "expiry_date": (1, 27)},
        "MRVB": {"document_number": (1, 9), "birth_date": (1, 19), "expiry_date": (1, 27)},
    }

    @staticmethod
    def check_keys(result):
        return [k for k in result if k.endswith("_check")]

    def test_valid_all_pass(self):
        for mrz_type, text in self.TEXTS.items():
            with self.subTest(mrz_type=mrz_type):
                result = fast_mrz.get_details(text, input_type="text")
                self.assertEqual(result["status"], "SUCCESS")
                self.assertEqual(self.check_keys(result), [n + "_check" for n in self.CHECKS[mrz_type]])
                self.assertTrue(all(result[k] == "PASS" for k in self.check_keys(result)))

    def test_one_failing_check(self):
        for mrz_type, digits in self.DIGITS.items():
            for name, (ln, pos) in digits.items():
                with self.subTest(mrz_type=mrz_type, check=name):
                    lines = self.TEXTS[mrz_type].split("\n")
                    wrong = "1" if lines[ln][pos] != "1" else "2"
                    lines[ln] = lines[ln][:pos] + wrong + lines[ln][pos + 1:]
                    result = fast_mrz.get_details("\n".join(lines), input_type="text")
                    self.assertEqual(result["status"], "FAILURE")
                    self.assertEqual(result[name + "_check"], "FAIL")
                    # the other field checks still pass (the composite check covers the changed digit)
                    for other in self.CHECKS[mrz_type]:
                        if other not in (name, "final"):
                            self.assertEqual(result[other + "_check"], "PASS")

    def test_reports_every_failing_check(self):
        lines = UK.split("\n")
        lines[1] = lines[1][:9] + "0" + lines[1][10:19] + "0" + lines[1][20:]    # document number and birth date
        result = fast_mrz.get_details("\n".join(lines), input_type="text")
        self.assertEqual(result["status_message"], "Document number checksum is not matching")
        self.assertEqual(result["document_number_check"], "FAIL")
        self.assertEqual(result["birth_date_check"], "FAIL")
        self.assertEqual(result["expiry_date_check"], "PASS")

    def test_existing_keys_unchanged(self):
        result = fast_mrz.get_details(UK, input_type="text")
        checks = self.check_keys(result)
        # the new keys come after every existing key, which keep their order and values
        self.assertEqual(list(result)[-len(checks):], checks)
        self.assertEqual(list(result)[:-len(checks)][-2:], ["mrz_text", "status"])
        self.assertEqual(result["document_number_checkdigit"], "2")
        self.assertEqual(fast_mrz.validate_mrz(UK), {"is_valid": True, "status_message": "The given mrz is valid"})

    def test_without_checkdigits(self):
        result = fast_mrz.get_details(UK, input_type="text", include_checkdigit=False)
        self.assertFalse([k for k in result if k.endswith("_checkdigit")])
        self.assertEqual(self.check_keys(result), [n + "_check" for n in self.CHECKS["TD3"]])

    def test_image_input(self):
        result = fast_mrz.get_details(DATA_DIR / "td1.jpg")
        self.assertEqual(self.check_keys(result), [n + "_check" for n in self.CHECKS["TD1"]])
        self.assertTrue(all(result[k] == "PASS" for k in self.check_keys(result)))

    def test_absent_without_mrz(self):
        for result in (fast_mrz.get_details(DATA_DIR / "nomrz.jpg"),
                       fast_mrz.get_details("", input_type="text"),
                       fast_mrz.get_details("HELLO\nWORLD", input_type="text")):
            self.assertEqual(self.check_keys(result), [])


class TestGenerateMrz(unittest.TestCase):
    TD1_FIELDS = ["document_code", "issuer_code", "surname", "given_name", "document_number", "nationality_code",
                  "birth_date", "sex", "expiry_date", "optional_data_1", "optional_data_2"]
    FIELDS = ["document_code", "issuer_code", "surname", "given_name", "document_number", "nationality_code",
              "birth_date", "sex", "expiry_date", "optional_data"]

    def fields(self, details):
        keys = self.TD1_FIELDS if details["mrz_type"] == "TD1" else self.FIELDS
        return {k: details[k] for k in keys}

    def round_trip(self, mrz_type, **fields):
        text = generate_mrz(mrz_type, **fields)
        details = fast_mrz.get_details(text, input_type="text")
        self.assertEqual(details["status"], "SUCCESS", text)
        self.assertEqual(details["mrz_type"], mrz_type)
        return text, details

    def test_reproduces_specimens(self):
        for text in [TD3, TD2, TD1, MRVA, MRVB, UK] + list(CHN.values()):
            with self.subTest(text=text.split("\n")[0]):
                details = fast_mrz.get_details(text, input_type="text")
                self.assertEqual(generate_mrz(details["mrz_type"], **self.fields(details)), text)

    def test_example(self):
        text = generate_mrz(
            "TD3", document_code="P", issuer_code="UTO", surname="Eriksson", given_name="Anna Maria",
            document_number="L898902C3", nationality_code="UTO", birth_date="1974-08-12", sex="F",
            expiry_date="2012-04-15", optional_data="ZE184226B")
        self.assertEqual(text, TD3)

    def test_round_trip_every_type(self):
        common = dict(issuer_code="D", surname="Mustermann", given_name="Erika", document_number="C01X00T47",
                      nationality_code="D", birth_date="1983-08-12", sex="F", expiry_date="2031-10-31")
        for mrz_type, code, extra in [("TD3", "P", {"optional_data": "123456"}),
                                      ("TD2", "ID", {"optional_data": "AB1"}),
                                      ("TD1", "ID", {"optional_data_1": "X12", "optional_data_2": "Y34"}),
                                      ("MRVA", "V", {"optional_data": "VISA1"}),
                                      ("MRVB", "VI", {"optional_data": ""})]:
            with self.subTest(mrz_type=mrz_type):
                fields = dict(common, document_code=code, **extra)
                _, details = self.round_trip(mrz_type, **fields)
                self.assertEqual(self.fields(details), dict(fields, surname="MUSTERMANN", given_name="ERIKA"))
                self.assertTrue(all(details[k] == "PASS" for k in details if k.endswith("_check")))

    def test_names(self):
        base = dict(document_code="P", issuer_code="FRA", document_number="12AB34567", nationality_code="FRA",
                    birth_date="1990-01-31", sex="M", expiry_date="2030-01-30")
        text, details = self.round_trip("TD3", surname="O'Brien-Lévêque", given_name="Jean  Éric", **base)
        self.assertEqual(generate_mrz("TD3", surname="Søren Ærø Straße", given_name=None, **base).split("\n")[0],
                         "P<FRASOEREN<AEROE<STRASSE<<<<<<<<<<<<<<<<<<<<<<<"[:44])
        self.assertTrue(text.startswith("P<FRAOBRIEN<LEVEQUE<<JEAN<ERIC<"))
        self.assertEqual((details["surname"], details["given_name"]), ("OBRIEN LEVEQUE", "JEAN ERIC"))
        # too long: cut at the field length, the surname kept whole
        text, details = self.round_trip("TD3", surname="Abcdefghijklmnopqrstuvwxyz", given_name="Bernadette Josephine",
                                        **base)
        self.assertEqual(text.split("\n")[0], "P<FRAABCDEFGHIJKLMNOPQRSTUVWXYZ<<BERNADETTE<")
        self.assertEqual((details["surname"], details["given_name"]), ("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "BERNADETTE"))

    def test_long_td1_document_number(self):
        fields = dict(document_code="I", issuer_code="UTO", surname="Eriksson", given_name="Anna",
                      document_number="D23145890734", nationality_code="UTO", birth_date="1974-08-12", sex="F",
                      expiry_date="2012-04-15")
        text, details = self.round_trip("TD1", **fields)
        self.assertEqual(text.split("\n")[0][14], "<")
        self.assertEqual(details["document_number"], "D23145890734")

    def test_none_is_empty(self):
        fields = dict(document_code="P", issuer_code="UTO", surname="Doe", document_number="X1")
        none = dict(given_name=None, nationality_code=None, birth_date=None, sex=None, expiry_date=None,
                    optional_data=None)
        self.assertEqual(generate_mrz("TD3", **fields, **none), generate_mrz("TD3", **fields))
        self.assertNotIn("NONE", generate_mrz("TD3", **fields, **none))

    def test_unknown_values(self):
        _, details = self.round_trip("TD3", document_code="P", issuer_code="UTO", surname="Doe",
                                     document_number="X1", birth_date="1980-00-00", expiry_date="2030-05-01")
        self.assertEqual((details["given_name"], details["sex"], details["birth_date"], details["nationality_code"]),
                         ("", "<", "1980-00-00", ""))
        self.assertEqual(generate_mrz("TD3", document_code="P", issuer_code="UTO", surname="Doe",
                                      document_number="X1", birth_date="800101"),
                         generate_mrz("TD3", document_code="P", issuer_code="UTO", surname="Doe",
                                      document_number="X1", birth_date="1980-01-01"))

    def test_invalid_input(self):
        ok = dict(document_code="P", issuer_code="UTO", surname="Doe", document_number="X1")
        cases = [
            ("TD4", {}),
            ("TD3", {"document_code": "V"}),                     # visa code for a passport format
            ("MRVA", {}),                                        # visa format without a V code
            ("TD3", {"document_number": "1234567890"}),          # too long for TD3
            ("TD3", {"document_number": "AB-12"}),
            ("TD3", {"birth_date": "2023-02-30"}),
            ("TD3", {"expiry_date": "15.04.2012"}),
            ("TD3", {"sex": "Q"}),
            ("TD3", {"optional_data": "A" * 15}),
            ("TD3", {"optional_data_1": "A"}),
            ("TD1", {"optional_data": "A"}),
            ("TD1", {"document_number": "D23145890734", "optional_data_1": "A"}),
            ("TD3", {"surname": ""}),
            ("TD3", {"surname": "D0E"}),
            ("TD3", {"issuer_code": "UTOP"}),
        ]
        for mrz_type, change in cases:
            with self.subTest(mrz_type=mrz_type, change=change):
                with self.assertRaises(ValueError):
                    generate_mrz(mrz_type, **dict(ok, **change))



class TestFrenchIdCard(unittest.TestCase):
    EXPECTED = {
        "mrz_type": "FRA_ID", "document_code": "ID", "issuer_code": "FRA", "document_number": "940975123400",
        "surname": "DUMONT", "given_name": "MARIE ANNE", "document_number_checkdigit": "8",
        "nationality_code": "", "birth_date": "1985-12-31", "birth_date_checkdigit": "6", "sex": "F",
        "expiry_date": "", "expiry_date_checkdigit": "", "optional_data": "", "issue_date": "1994-09",
        "administrative_code": "750123", "final_checkdigit": "4", "mrz_text": FRA_ID, "status": "SUCCESS",
        "document_number_check": "PASS", "birth_date_check": "PASS", "final_check": "PASS",
    }

    def test_text(self):
        result = fast_mrz.get_details(FRA_ID, input_type="text")
        self.assertEqual(result, self.EXPECTED)
        self.assertEqual(list(result), list(self.EXPECTED))
        self.assertEqual(fast_mrz.validate_mrz(FRA_ID), {"is_valid": True, "status_message": "The given mrz is valid"})

    def test_keys_follow_td2(self):
        # every key of a TD2 result, in the same order; the card adds issue_date and administrative_code
        td2 = [k for k in fast_mrz.get_details(TD2, input_type="text") if k != "expiry_date_check"]
        fra = [k for k in fast_mrz.get_details(FRA_ID, input_type="text")
               if k not in ("issue_date", "administrative_code")]
        self.assertEqual(fra, td2)
        result = fast_mrz.get_details(FRA_ID, input_type="text", include_checkdigit=False)
        self.assertFalse([k for k in result if k.endswith("_checkdigit")])

    def test_image(self):
        self.assertEqual(fast_mrz.get_details(DATA_DIR / "fra_id.jpg"), self.EXPECTED)
        self.assertEqual(fast_mrz.read(DATA_DIR / "fra_id.jpg").mrz_type, "FRA_ID")

    def test_failing_checks(self):
        cases = [((1, 12), "document_number_check", "Document number checksum is not matching"),
                 ((1, 33), "birth_date_check", "Date of birth checksum is not matching"),
                 ((1, 35), "final_check", "Final checksum is not matching"),
                 ((0, 33), "final_check", "Final checksum is not matching")]    # office code: final check only
        for (ln, pos), key, message in cases:
            with self.subTest(key=key, pos=pos):
                lines = FRA_ID.split("\n")
                lines[ln] = lines[ln][:pos] + ("1" if lines[ln][pos] != "1" else "2") + lines[ln][pos + 1:]
                result = fast_mrz.get_details("\n".join(lines), input_type="text")
                self.assertEqual(result["mrz_type"], "FRA_ID")
                self.assertEqual((result["status"], result["status_message"], result[key]),
                                 ("FAILURE", message, "FAIL"))

    def test_icao_td2_from_france_stays_td2(self):
        text = generate_mrz("TD2", document_code="ID", issuer_code="FRA", surname="Dumont", given_name="Marie",
                            document_number="X4RTBPFW4", nationality_code="FRA", birth_date="1985-12-31",
                            sex="F", expiry_date="2031-01-01")
        self.assertTrue(text.startswith("IDFRA"))
        result = fast_mrz.get_details(text, input_type="text")
        self.assertEqual((result["mrz_type"], result["status"]), ("TD2", "SUCCESS"))

    def test_repair(self):
        lines = FRA_ID.split("\n")
        # card number digit 3 read as 8, birth date digit 5 read as 3: both check digits fail
        misread = [lines[0], lines[1][:8] + "8" + lines[1][9:28] + "3" + lines[1][29:]]
        probs = _onehot_probs(misread)
        _hesitate(probs, 1, 8, "8", "3")
        _hesitate(probs, 1, 28, "3", "5")
        mrz_type, fixed, _ = parser.repair(misread, probs)
        self.assertEqual((mrz_type, "\n".join(fixed)), ("FRA_ID", FRA_ID))
        # strict mode keeps the misread digits, so the checks fail
        mrz_type, fixed, _ = parser.repair(misread, probs, strict=True)
        self.assertEqual((mrz_type, fixed), ("FRA_ID", misread))
        result = parser.parse(fixed)
        self.assertEqual((result["status"], result["document_number_check"], result["birth_date_check"]),
                         ("FAILURE", "FAIL", "FAIL"))
        # a letter in a digit position is still fixed by the character rules in strict mode
        letter = [lines[0], lines[1][:8] + "B" + lines[1][9:]]
        probs = _onehot_probs(letter)
        _hesitate(probs, 1, 8, "B", "3")
        self.assertEqual(parser.repair(letter, probs, strict=True)[1], lines)

    def test_misread_document_code(self):
        # "IDFRA" read as "1DFRA": the TD2 masks turn it back into a letter, then the card is recognised
        lines = FRA_ID.split("\n")
        misread = ["1" + lines[0][1:], lines[1]]
        probs = _onehot_probs(misread)
        _hesitate(probs, 0, 0, "1", "I")
        mrz_type, fixed, _ = parser.repair(misread, probs)
        self.assertEqual((mrz_type, "\n".join(fixed)), ("FRA_ID", FRA_ID))

    def test_not_generated(self):
        with self.assertRaises(ValueError):
            generate_mrz("FRA_ID", document_code="ID", issuer_code="FRA", surname="Dumont", document_number="1")



class TestAsync(unittest.IsolatedAsyncioTestCase):
    IMAGES = ["td3.jpg", "td2.jpg", "td1.jpg", "mrva.jpg", "mrvb.jpg", "passport_uk.jpg", "fra_id.jpg", "nomrz.jpg"]

    async def asyncSetUp(self):
        # the tests call the blocking methods in the loop to get the expected results; don't log them as slow
        asyncio.get_running_loop().slow_callback_duration = 60

    async def test_same_as_sync(self):
        for name in self.IMAGES:
            with self.subTest(name=name):
                path = DATA_DIR / name
                self.assertEqual(await fast_mrz.get_details_async(path), fast_mrz.get_details(path))
                self.assertEqual(await fast_mrz.get_details_async(path, ignore_parse=True),
                                 fast_mrz.get_details(path, ignore_parse=True))
                self.assertEqual(await fast_mrz.read_async(path), fast_mrz.read(path))
        image = cv2.imread(str(DATA_DIR / "td3.jpg"))
        self.assertEqual(await fast_mrz.read_async(image, input_type="numpy"), fast_mrz.read(image, input_type="numpy"))
        self.assertEqual(await fast_mrz.get_details_async(TD3, "text", include_checkdigit=False),
                         fast_mrz.get_details(TD3, "text", include_checkdigit=False))
        strip = await fast_mrz.get_mrz_image_async(DATA_DIR / "td3.jpg")
        self.assertTrue(np.array_equal(strip, fast_mrz.get_mrz_image(DATA_DIR / "td3.jpg")))
        face = await fast_mrz.get_face_image_async(DATA_DIR / "td3.jpg")
        self.assertTrue(np.array_equal(face, fast_mrz.get_face_image(DATA_DIR / "td3.jpg")))
        reading = await fast_mrz.read_async(DATA_DIR / "td3.jpg")
        with mock.patch.object(fast_mrz, "_read", wraps=fast_mrz._read) as read_spy:
            self.assertTrue(np.array_equal(strip, await fast_mrz.get_mrz_image_async(DATA_DIR / "td3.jpg", reading=reading)))
            self.assertTrue(np.array_equal(face, await fast_mrz.get_face_image_async(DATA_DIR / "td3.jpg", reading=reading)))
        self.assertEqual(read_spy.call_count, 0)
        self.assertIsNone(await fast_mrz.get_face_image_async(DATA_DIR / "nomrz.jpg"))

    async def test_strict(self):
        reader = FastMRZ()
        reader.recognizer = _MisreadRecognizer(reader.recognizer, UK.split("\n")[1], 16, "6", "5")
        result = await reader.get_details_async(DATA_DIR / "passport_uk.jpg", strict=True)
        self.assertEqual(result, reader.get_details(DATA_DIR / "passport_uk.jpg", strict=True))
        self.assertEqual(result["status"], "FAILURE")    # the misread is not repaired in strict mode
        self.assertEqual((await reader.get_details_async(DATA_DIR / "passport_uk.jpg"))["status"], "SUCCESS")

    async def test_concurrent(self):
        paths = [DATA_DIR / name for name in self.IMAGES] * 3
        results = await asyncio.gather(*(fast_mrz.get_details_async(p) for p in paths))
        self.assertEqual(results, [fast_mrz.get_details(p) for p in paths])

    async def test_batch(self):
        paths = [DATA_DIR / name for name in self.IMAGES] + [DATA_DIR / "missing.jpg"]
        expected = fast_mrz.get_details_batch(paths)
        self.assertEqual(await fast_mrz.get_details_batch_async(paths), expected)
        # a generator is fine too
        self.assertEqual(await fast_mrz.get_details_batch_async(p for p in paths), expected)
        self.assertEqual(await fast_mrz.get_details_batch_async(paths, ignore_parse=True, workers=1),
                         fast_mrz.get_details_batch(paths, ignore_parse=True, workers=1))

    async def test_errors_propagate(self):
        with self.assertRaises(ValueError):
            await fast_mrz.get_details_async(DATA_DIR / "missing.jpg")
        with self.assertRaises(ValueError):
            await fast_mrz.read_async(b"not an image", input_type="bytes")

    async def test_does_not_block_the_loop(self):
        ticks = 0
        done = asyncio.Event()

        async def ticker():
            nonlocal ticks
            while not done.is_set():
                ticks += 1
                await asyncio.sleep(0.001)

        task = asyncio.ensure_future(ticker())
        await asyncio.sleep(0)
        await fast_mrz.get_details_async(DATA_DIR / "chn_passport_scan.jpg")
        done.set()
        await task
        self.assertGreater(ticks, 3)    # the loop kept running while the image was read


class TestFaceImage(unittest.TestCase):
    WITH_PORTRAIT = ["td3.jpg", "td2.jpg", "td1.jpg", "mrva.jpg", "mrvb.jpg", "passport_uk.jpg", "fra_id.jpg"]
    ROTATIONS = {0: None, 90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}

    def assertPortrait(self, face):
        self.assertIsInstance(face, np.ndarray)
        self.assertEqual(face.dtype, np.uint8)
        self.assertEqual(face.ndim, 3)
        self.assertEqual(face.shape[2], 3)
        h, w = face.shape[:2]
        self.assertGreater(h, w)            # portrait format
        self.assertGreater(w, 50)
        # the crop holds exactly one clear face
        self.assertEqual(len(fast_mrz.face_detector(face)), 1)

    @staticmethod
    def landmarks(face):
        """YuNet landmarks of the face in a crop: (eyes y, mouth y, eyes centre x, mouth centre x)."""
        det = fast_mrz.face_detector.detector
        det.setInputSize((face.shape[1], face.shape[0]))
        f = det.detect(face)[1][0]
        return (f[5] + f[7]) / 2, (f[11] + f[13]) / 2, (f[4] + f[6]) / 2, (f[10] + f[12]) / 2

    def test_samples_all_rotations(self):
        for name in self.WITH_PORTRAIT:
            image = cv2.imread(str(DATA_DIR / name))
            upright_face = fast_mrz.get_face_image(image, input_type="numpy")
            self.assertPortrait(upright_face)
            for angle, code in self.ROTATIONS.items():
                with self.subTest(name=name, angle=angle):
                    rotated = image if code is None else cv2.rotate(image, code)
                    face = fast_mrz.get_face_image(rotated, input_type="numpy")
                    self.assertPortrait(face)
                    # returned upright: eyes above the mouth, and about the same crop as for the upright document
                    eyes_y, mouth_y, eyes_x, mouth_x = self.landmarks(face)
                    self.assertGreater(mouth_y - eyes_y, 0.1 * face.shape[0])
                    self.assertLess(abs(mouth_x - eyes_x), 0.1 * face.shape[1])
                    self.assertAlmostEqual(face.shape[1] / float(upright_face.shape[1]), 1.0, delta=0.1)

    def test_no_portrait(self):
        # no MRZ, and documents whose photo area holds no face (the Chinese samples have a grey blob)
        for name in ["nomrz.jpg", "chn_passport_scan.jpg", "chn_passport_photo.jpg", "chn_passport_rotated.jpg",
                     "chn_passport_lowres.jpg"]:
            with self.subTest(name=name):
                self.assertIsNone(fast_mrz.get_face_image(DATA_DIR / name))
        self.assertIsNone(fast_mrz.get_face_image(np.full((600, 800, 3), 255, np.uint8), input_type="numpy"))

    def face_box(self, image):
        x, y, w, h, _ = fast_mrz.face_detector(image)[0]
        return int(x - 0.4 * w), int(y - 0.6 * h), int(1.8 * w), int(2.2 * h)

    def test_photo_removed(self):
        image = cv2.imread(str(DATA_DIR / "td3.jpg"))
        x, y, w, h = self.face_box(image)
        image[y:y + h, x:x + w] = 255
        self.assertIsNotNone(fast_mrz.read(image, input_type="numpy"))
        self.assertIsNone(fast_mrz.get_face_image(image, input_type="numpy"))

    def test_face_outside_photo_area(self):
        # a face where the layout has no portrait (right of the MRZ's centre) is not the holder's photo
        image = cv2.imread(str(DATA_DIR / "td3.jpg"))
        x, y, w, h = self.face_box(image)
        photo = image[y:y + h, x:x + w].copy()
        image[y:y + h, x:x + w] = 255
        x2 = image.shape[1] - w - 10
        image[y:y + h, x2:x2 + w] = photo
        self.assertEqual(len(fast_mrz.face_detector(image)), 1)
        self.assertIsNotNone(fast_mrz.read(image, input_type="numpy"))
        self.assertIsNone(fast_mrz.get_face_image(image, input_type="numpy"))

    def test_input_types(self):
        path = DATA_DIR / "td3.jpg"
        expected = fast_mrz.get_face_image(path)
        raw = path.read_bytes()
        self.assertTrue(np.array_equal(fast_mrz.get_face_image(str(path)), expected))
        self.assertTrue(np.array_equal(fast_mrz.get_face_image(raw, input_type="bytes"), expected))
        self.assertTrue(np.array_equal(
            fast_mrz.get_face_image(base64.b64encode(raw).decode(), input_type="base64"), expected))
        # a grey image gives a 3-channel (grey) crop
        gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        face = fast_mrz.get_face_image(gray, input_type="numpy")
        self.assertPortrait(face)
        self.assertTrue(np.array_equal(face[:, :, 0], face[:, :, 2]))
        # PDF pages are rendered in colour
        face = fast_mrz.get_face_image(make_pdf(path), input_type="pdf")
        self.assertPortrait(face)
        self.assertGreater(float(np.abs(face[:, :, 0].astype(int) - face[:, :, 2].astype(int)).mean()), 5)
        self.assertIsNone(fast_mrz.get_face_image(make_pdf(DATA_DIR / "nomrz.jpg"), input_type="pdf"))
        with self.assertRaisesRegex(ValueError, "needs an image"):
            fast_mrz.get_face_image(TD3, input_type="text")
        with self.assertRaises(ValueError):
            fast_mrz.get_face_image("does/not/exist.jpg")

    def test_threads(self):
        paths = [DATA_DIR / n for n in self.WITH_PORTRAIT] * 2
        expected = [fast_mrz.get_face_image(p) for p in paths]
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(fast_mrz.get_face_image, paths))
        for got, want in zip(results, expected):
            self.assertTrue(np.array_equal(got, want))

    def test_face_detector_loaded_lazily(self):
        reader = FastMRZ()
        self.assertIsNone(reader._face_detector)
        reader.get_details(DATA_DIR / "td3.jpg")
        self.assertIsNone(reader._face_detector)
        self.assertIsNotNone(reader.get_face_image(DATA_DIR / "td3.jpg"))
        self.assertIsNotNone(reader._face_detector)


class TestCLI(unittest.TestCase):
    """The fastmrz command (#82)."""

    def run_cli(self, *argv, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        stdin_patch = (mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin)))
                       if stdin is not None else contextlib.nullcontext())
        with stdin_patch, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main([str(a) for a in argv])
            except SystemExit as exc:    # argparse: --help, --version, wrong arguments
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_read_json(self):
        code, out, _ = self.run_cli(DATA_DIR / "td3.jpg")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), fast_mrz.get_details(DATA_DIR / "td3.jpg"))

    def test_read_options(self):
        code, out, _ = self.run_cli(DATA_DIR / "td3.jpg", "--no-checkdigit", "--strict")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), fast_mrz.get_details(DATA_DIR / "td3.jpg", include_checkdigit=False,
                                                               strict=True))
        code, out, _ = self.run_cli(DATA_DIR / "td3.jpg", "--text")
        self.assertEqual((code, out), (0, TD3 + "\n"))

    def test_several_files(self):
        files = [DATA_DIR / "td1.jpg", DATA_DIR / "nomrz.jpg", "does/not/exist.jpg", DATA_DIR / "td2.jpg"]
        for workers in ("1", "4"):
            code, out, _ = self.run_cli(*files, "--workers", workers)
            self.assertEqual(code, 1)    # one file failed
            rows = [json.loads(line) for line in out.splitlines()]
            self.assertEqual([r["file"] for r in rows], [str(f) for f in files])
            self.assertEqual([r["status"] for r in rows], ["SUCCESS", "FAILURE", "FAILURE", "SUCCESS"])
            self.assertEqual(rows[0]["mrz_text"], TD1)
            self.assertEqual(rows[1]["status_message"], "No MRZ detected")
        code, out, err = self.run_cli(DATA_DIR / "td3.jpg", DATA_DIR / "nomrz.jpg", "--text")
        self.assertEqual(code, 1)
        self.assertEqual(out, "# %s\n%s\n\n# %s\n\n" % (DATA_DIR / "td3.jpg", TD3, DATA_DIR / "nomrz.jpg"))
        self.assertIn("No MRZ detected", err)
        code, out, _ = self.run_cli(DATA_DIR / "td3.jpg", DATA_DIR / "td2.jpg")
        self.assertEqual(code, 0)

    def test_pdf_and_stdin(self):
        pdf = make_pdf(DATA_DIR / "td3.jpg")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "SCAN.PDF"
            path.write_bytes(pdf)
            self.assertEqual(self.run_cli(path, "--text")[:2], (0, TD3 + "\n"))
        self.assertEqual(self.run_cli("-", "--text", stdin=pdf)[:2], (0, TD3 + "\n"))
        image = (DATA_DIR / "td2.jpg").read_bytes()
        self.assertEqual(self.run_cli("-", "--text", stdin=image)[:2], (0, TD2 + "\n"))
        self.assertEqual(self.run_cli("-", "-", stdin=image)[0], 2)

    def test_save_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            face, strip = Path(tmp) / "face.jpg", Path(tmp) / "mrz.png"
            code, _, _ = self.run_cli(DATA_DIR / "td3.jpg", "--face", face, "--mrz-image", strip)
            self.assertEqual(code, 0)
            self.assertEqual(cv2.imread(str(strip), cv2.IMREAD_GRAYSCALE).shape, (2 * LINE_H, LINE_W))
            self.assertEqual(cv2.imread(str(face)).ndim, 3)
            missing = Path(tmp) / "none.jpg"
            code, _, err = self.run_cli(DATA_DIR / "nomrz.jpg", "--face", missing)
            self.assertEqual(code, 1)
            self.assertFalse(missing.exists())
            self.assertIn("not written", err)
            code, _, err = self.run_cli(DATA_DIR / "td3.jpg", "--face", Path(tmp) / "face.xyz")
            self.assertEqual(code, 2)
            self.assertIn("image extension", err)
            code, _, err = self.run_cli(DATA_DIR / "td3.jpg", "--face", Path(tmp) / "no" / "dir.jpg")
            self.assertEqual(code, 1)
            self.assertIn("cannot write", err)
        code, _, err = self.run_cli(DATA_DIR / "td3.jpg", DATA_DIR / "td2.jpg", "--face", "x.jpg")
        self.assertEqual(code, 2)
        self.assertIn("exactly one FILE", err)

    def test_validate(self):
        code, out, _ = self.run_cli("validate", *TD3.split("\n"))
        self.assertEqual((code, json.loads(out)["is_valid"]), (0, True))
        bad = TD3.replace("L898902C36", "L898902C37")
        code, out, _ = self.run_cli("validate", stdin=(bad + "\n").encode())
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), fast_mrz.validate_mrz(bad))

    def test_generate(self):
        code, out, _ = self.run_cli(
            "generate", "td3", "--document-code", "P", "--issuer-code", "UTO", "--surname", "Eriksson",
            "--given-name", "Anna Maria", "--document-number", "L898902C3", "--nationality-code", "UTO",
            "--birth-date", "1974-08-12", "--sex", "F", "--expiry-date", "2012-04-15",
            "--optional-data", "ZE184226B")
        self.assertEqual((code, out), (0, TD3 + "\n"))
        code, _, err = self.run_cli("generate", "TD3", "--document-code", "V", "--issuer-code", "UTO",
                                    "--surname", "X", "--document-number", "1")
        self.assertEqual(code, 2)
        self.assertIn("must not start with V", err)
        self.assertEqual(self.run_cli("generate", "TD3", "--surname", "X")[0], 2)    # required fields missing

    def test_usage_errors(self):
        self.assertEqual(self.run_cli()[0], 2)
        self.assertEqual(self.run_cli(DATA_DIR / "td3.jpg", "--workers", "0")[0], 2)
        code, out, _ = self.run_cli("--version")
        self.assertEqual((code, out.strip()), (0, "fastmrz " + __version__))

    def test_empty_input(self):
        self.assertEqual(self.run_cli("-", stdin=b"")[0], 1)
        for input_type in ("bytes", "base64"):
            with self.assertRaisesRegex(ValueError, "not a valid image"):
                fast_mrz.get_details(b"", input_type=input_type)
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty.jpg"
            empty.write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "not a valid image"):
                fast_mrz.get_details(empty)

    def test_closed_pipe(self):
        """`fastmrz *.jpg | head -1`: no traceback when the reader stops early."""
        files = [str(DATA_DIR / "td3.jpg")] * 300
        proc = subprocess.Popen([sys.executable, "-m", "fastmrz", "--workers", "1", *files],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertTrue(proc.stdout.readline().startswith(b'{"file"'))
        proc.stdout.close()
        stderr = proc.stderr.read()
        proc.stderr.close()
        self.assertEqual(proc.wait(timeout=300), 1)
        self.assertNotIn(b"Traceback", stderr)
        self.assertNotIn(b"BrokenPipeError", stderr)

    def test_python_m(self):
        proc = subprocess.run([sys.executable, "-m", "fastmrz", str(DATA_DIR / "td3.jpg"), "--text"],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual((proc.returncode, proc.stdout), (0, TD3 + "\n"))


if __name__ == "__main__":
    unittest.main()
