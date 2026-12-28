# Command Line

`pip install fastmrz` installs the `fastmrz` command. `python -m fastmrz` does the same, for example when the
command is not on your `PATH`.

## Read a document

```bash
fastmrz passport.jpg
```

Prints the result of [`get_details`](api-reference.md#get_details) as JSON:

```json
{
  "mrz_type": "TD3",
  "document_code": "P",
  "issuer_code": "UTO",
  "document_number": "L898902C3",
  ...
  "status": "SUCCESS",
  ...
}
```

A file ending in `.pdf` (any case) is read as a PDF; any other file as an image. `-` reads one file from standard
input, image or PDF:

```bash
curl -s https://example.com/scan.pdf | fastmrz -
```

## Options

| Option | Effect |
|---|---|
| `--text` | Print only the MRZ text |
| `--strict` | Do not repair misread characters with the check digits ([strict mode](usage.md#strict-mode-no-automatic-repair)) |
| `--no-checkdigit` | Leave out the `*_checkdigit` keys |
| `--workers N` | Files read in parallel. Default: the number of CPUs, at most 8 |
| `--face OUT` | Save the holder's portrait ([`get_face_image`](api-reference.md#get_face_image)) |
| `--mrz-image OUT` | Save the MRZ as the recogniser saw it ([`get_mrz_image`](api-reference.md#get_mrz_image)) |
| `--version` | Print the FastMRZ version |

`--face` and `--mrz-image` take one input file. The image format follows the extension of `OUT` (`.png`, `.jpg`,
...). A file that cannot be written, or a document without a portrait, gives a message and exit code 1.

```bash
fastmrz passport.jpg --text --face portrait.jpg --mrz-image mrz.png
```

## Many files

With more than one file, each result is printed on its own line as JSON (JSON Lines), with the file name in `file`:

```bash
fastmrz scans/*.jpg scans/*.pdf > results.jsonl
```

```json
{"file": "scans/a.jpg", "mrz_type": "TD3", ..., "status": "SUCCESS", ...}
{"file": "scans/b.jpg", "status": "FAILURE", "status_message": "No MRZ detected"}
```

A file that cannot be read does not stop the others: its result is `FAILURE` with the reason. With `--text`, each
MRZ comes after a `# <file>` line, followed by an empty line, and failures are reported on standard error.

## Validate MRZ text

```bash
fastmrz validate "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<" "L898902C36UTO7408122F1204159ZE184226B<<<<<10"
```

Give the lines as separate arguments, or pipe the MRZ text in (`fastmrz validate < mrz.txt`). Prints the result of
[`validate_mrz`](api-reference.md#validate_mrz):

```json
{
  "is_valid": true,
  "status_message": "The given mrz is valid"
}
```

## Build an MRZ

```bash
fastmrz generate TD3 --document-code P --issuer-code UTO --surname Eriksson --given-name "Anna Maria" \
    --document-number L898902C3 --nationality-code UTO --birth-date 1974-08-12 --sex F \
    --expiry-date 2012-04-15 --optional-data ZE184226B
```

```text
P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<
L898902C36UTO7408122F1204159ZE184226B<<<<<10
```

`TYPE` is `TD1`, `TD2`, `TD3`, `MRVA` or `MRVB`. The options are the arguments of
[`generate_mrz`](api-reference.md#generate_mrz) with `-` for `_`: `--document-code`, `--issuer-code`, `--surname`
and `--document-number` are required; `--given-name`, `--nationality-code`, `--birth-date`, `--sex`,
`--expiry-date`, `--optional-data`, `--optional-data-1` and `--optional-data-2` are optional.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Every file was read with `status: SUCCESS`, the MRZ is valid, or the MRZ was built |
| `1` | At least one file has no MRZ, a failed check digit or could not be read; the MRZ is not valid; or an image could not be saved |
| `2` | Wrong arguments, or a field that `generate` cannot use |

So a script can check a document without reading the output:

```bash
if fastmrz passport.jpg > result.json; then
    echo "MRZ read, every check digit valid"
fi
```

`fastmrz --help`, `fastmrz validate --help` and `fastmrz generate --help` list every option.
