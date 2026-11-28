# Label Printer Prototype

This project generates printable A4 sheets with serialized labels.

It takes:
- a single-label PDF template prepared by the designer,
- one or more CSV files with serial numbers,
- a TOML config with the HERMA sheet geometry and serial text position.

The script does not edit text inside the template PDF. It uses the PDF as the label background and draws the serial number on top of it, then places the finished labels onto an A4 sheet.

## Install

```bash
uv sync
```

## Run

Example:

```bash
uv run python src/label_printer/main.py \
  --config configs/herma-4221.toml \
  --serials serials/serials.csv \
  --output build/labels.pdf
```

Example for continuing on a partially used sheet from sticker slot 18:

```bash
uv run python src/label_printer/main.py \
  --config configs/herma-4221.toml \
  --serials serials/serials.csv \
  --start-position 18 \
  --output build/labels-page-tail.pdf
```

Example for serial-only stickers without a PDF template:

```bash
uv run python src/label_printer/main.py \
  --config configs/avery-l4778-serial-only.example.toml \
  --serials serials/serials.csv \
  --output build/serial-only-labels.pdf
```

## Config

The config files live in `configs/` and use millimeters for all layout values.

Main sections:
- `[page]`: target sheet size.
- `[sheet]`: sticker grid on the A4 sheet using manufacturer dimensions.
- `[label]`: single-label template path and size. Use `template_pdf = ""` for no template.
- `[label.serial]`: where and how to draw the serial number on top of the label template.
- `[serials]`: default CSV column name.

Important values:
- `left_margin_mm` and `top_margin_mm`: offset of the first sticker from the A4 edges.
- `label_width_mm` and `label_height_mm`: sticker size from the manufacturer sheet spec.
- `horizontal_gap_mm` and `vertical_gap_mm`: gap between neighboring stickers.
- `vertical_row_compensation_mm`: extra upward or downward correction applied for each next row.
- `x_mm`: serial start position from the left edge of one label.
- `baseline_from_bottom_mm`: text baseline from the bottom edge of one label.
- `font_name`: reportlab built-in font name or your custom registered font name.
- `font_path`: optional path to a `.ttf` or `.otf` file relative to the config.
- `max_width_mm`: optional width limit, after which the font is shrunk to fit.
- `uppercase`: convert serials to uppercase before drawing.

The script computes the sheet pitch automatically:
- `horizontal_pitch = label_width_mm + horizontal_gap_mm`
- `vertical_pitch = label_height_mm + vertical_gap_mm`

Row compensation is applied separately after the pitch calculation:
- `y_corrected = y + row * vertical_row_compensation_mm`

Use a positive value when lower rows print too low and need to be lifted upward.

The `[sheet]` section now accepts only the manufacturer-style values above. The old
`horizontal_pitch_mm` and `vertical_pitch_mm` fields are no longer supported.

The bundled HERMA 4221 values are a practical starting point. If your print lands a little off, tweak the margins or serial coordinates by fractions of a millimeter and re-run.

Example with Arial from a local TTF file:

```toml
[label.serial]
font_name = "Arial"
font_path = "../fonts/arial.ttf"
```

If `font_path` is omitted, the script will also try to find a matching system font by
`font_name` in common Windows, Linux, and macOS font directories.

For simple serial-only stickers, leave `template_pdf` empty and center the text:

```toml
[label]
template_pdf = ""

[label.serial]
x_mm = 0
max_width_mm = 45.72
align = "center"
```

## CSV input

By default the prototype reads the first column if `column` is not configured. If you set `[serials].column = "MAC"` or pass `--column MAC`, it will use that named column from the CSV.

## Notes

- The single-label PDF template must contain exactly one page when `template_pdf` is used.
- The prototype starts on a fresh sheet by default. Use `--start-position` to resume on a partially used sheet.
- Multiple CSV files can be passed to `--serials`; they will be appended in the given order.
