from __future__ import annotations

import argparse
import csv
import os
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from pdfrw import PdfReader
from pdfrw.buildxobj import pagexobj
from pdfrw.toreportlab import makerl
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

MM_TO_POINTS = 72 / 25.4


def mm_to_points(value_mm: float) -> float:
    return value_mm * MM_TO_POINTS


@dataclass(frozen=True)
class PageConfig:
    width_pt: float
    height_pt: float


@dataclass(frozen=True)
class SheetConfig:
    columns: int
    rows: int
    left_margin_pt: float
    top_margin_pt: float
    label_width_pt: float
    label_height_pt: float
    horizontal_pitch_pt: float
    vertical_pitch_pt: float
    vertical_row_compensation_pt: float

    @property
    def labels_per_page(self) -> int:
        return self.columns * self.rows


@dataclass(frozen=True)
class SerialRenderConfig:
    x_pt: float
    baseline_y_pt: float
    font_name: str
    font_path: Path | None
    font_size_pt: float
    max_width_pt: float | None
    align: str
    char_spacing_pt: float
    uppercase: bool


@dataclass(frozen=True)
class LabelConfig:
    template_pdf: Path | None
    width_pt: float | None
    height_pt: float | None
    serial: SerialRenderConfig


@dataclass(frozen=True)
class AppConfig:
    page: PageConfig
    sheet: SheetConfig
    label: LabelConfig
    serial_column: str | None


def load_config(config_path: Path) -> AppConfig:
    with config_path.open("rb") as handle:
        raw = tomllib.load(handle)

    page_raw = raw["page"]
    sheet_raw = raw["sheet"]
    label_raw = raw["label"]
    serial_raw = label_raw["serial"]

    page_width_pt, page_height_pt = parse_page_size(page_raw)

    label_width_mm = label_raw.get("width_mm")
    label_height_mm = label_raw.get("height_mm")
    if label_width_mm is None or label_height_mm is None:
        raise ValueError("Label config must define width_mm and height_mm.")

    sheet_label_width_mm = float(sheet_raw["label_width_mm"])
    sheet_label_height_mm = float(sheet_raw["label_height_mm"])
    horizontal_pitch_mm = sheet_label_width_mm + float(sheet_raw["horizontal_gap_mm"])
    vertical_pitch_mm = sheet_label_height_mm + float(sheet_raw["vertical_gap_mm"])

    template_pdf_raw = str(label_raw.get("template_pdf", "")).strip()

    return AppConfig(
        page=PageConfig(width_pt=page_width_pt, height_pt=page_height_pt),
        sheet=SheetConfig(
            columns=int(sheet_raw["columns"]),
            rows=int(sheet_raw["rows"]),
            left_margin_pt=mm_to_points(float(sheet_raw["left_margin_mm"])),
            top_margin_pt=mm_to_points(float(sheet_raw["top_margin_mm"])),
            label_width_pt=mm_to_points(sheet_label_width_mm),
            label_height_pt=mm_to_points(sheet_label_height_mm),
            horizontal_pitch_pt=mm_to_points(horizontal_pitch_mm),
            vertical_pitch_pt=mm_to_points(vertical_pitch_mm),
            vertical_row_compensation_pt=mm_to_points(
                float(sheet_raw.get("vertical_row_compensation_mm", 0))
            ),
        ),
        label=LabelConfig(
            template_pdf=(
                (config_path.parent / template_pdf_raw).resolve()
                if template_pdf_raw
                else None
            ),
            width_pt=mm_to_points(float(label_width_mm)) if label_width_mm else None,
            height_pt=mm_to_points(float(label_height_mm)) if label_height_mm else None,
            serial=SerialRenderConfig(
                x_pt=mm_to_points(float(serial_raw["x_mm"])),
                baseline_y_pt=mm_to_points(
                    float(serial_raw["baseline_from_bottom_mm"])
                ),
                font_name=str(serial_raw.get("font_name", "Helvetica")),
                font_path=(
                    (config_path.parent / serial_raw["font_path"]).resolve()
                    if "font_path" in serial_raw
                    else None
                ),
                font_size_pt=float(serial_raw.get("font_size_pt", 8)),
                max_width_pt=(
                    mm_to_points(float(serial_raw["max_width_mm"]))
                    if "max_width_mm" in serial_raw
                    else None
                ),
                align=str(serial_raw.get("align", "left")),
                char_spacing_pt=float(serial_raw.get("char_spacing_pt", 0)),
                uppercase=bool(serial_raw.get("uppercase", True)),
            ),
        ),
        serial_column=raw.get("serials", {}).get("column"),
    )


def parse_page_size(page_raw: dict[str, object]) -> tuple[float, float]:
    size_name = str(page_raw.get("size", "A4")).upper()
    if size_name == "A4":
        return A4

    width_mm = float(page_raw["width_mm"])
    height_mm = float(page_raw["height_mm"])
    return mm_to_points(width_mm), mm_to_points(height_mm)


def detect_csv_dialect(sample: str) -> csv.Dialect:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;|\t")
    except csv.Error:
        return csv.get_dialect("excel")


def read_serials_from_csv(csv_path: Path, column_name: str | None) -> list[str]:
    sample = csv_path.read_text(encoding="utf-8")
    dialect = detect_csv_dialect(sample[:4096])

    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        if column_name:
            reader = csv.DictReader(handle, dialect=dialect)
            if reader.fieldnames is None or column_name not in reader.fieldnames:
                available = ", ".join(reader.fieldnames or [])
                raise ValueError(
                    f"Column '{column_name}' was not found in {csv_path}. "
                    f"Available columns: {available or 'none'}."
                )

            return [
                row[column_name].strip()
                for row in reader
                if row.get(column_name) and row[column_name].strip()
            ]

        first_reader = csv.reader(handle, dialect=dialect)
        rows = list(first_reader)

    values: list[str] = []
    for row in rows:
        if not row:
            continue
        cell = row[0].strip()
        if cell:
            values.append(cell)

    return values


def draw_serial(
    pdf: canvas.Canvas,
    serial: str,
    config: SerialRenderConfig,
) -> None:
    text = serial.upper() if config.uppercase else serial
    font_size = config.font_size_pt

    if config.max_width_pt:
        width = stringWidth(text, config.font_name, font_size)
        if width > config.max_width_pt and width > 0:
            font_size = font_size * (config.max_width_pt / width)

    text_width = stringWidth(text, config.font_name, font_size)
    x_pt = config.x_pt
    if config.align == "center" and config.max_width_pt:
        x_pt += (config.max_width_pt - text_width) / 2
    elif config.align == "right" and config.max_width_pt:
        x_pt += config.max_width_pt - text_width

    text_object = pdf.beginText(x_pt, config.baseline_y_pt)
    text_object.setFont(config.font_name, font_size)
    if config.char_spacing_pt:
        text_object.setCharSpace(config.char_spacing_pt)
    text_object.textLine(text)
    pdf.drawText(text_object)


def ensure_font_registered(config: SerialRenderConfig) -> None:
    if config.font_name in pdfmetrics.standardFonts or (
        config.font_name in pdfmetrics.getRegisteredFontNames()
    ):
        return

    font_path = config.font_path or find_system_font(config.font_name)
    if font_path is None:
        raise ValueError(
            f"Unknown font '{config.font_name}'. "
            "Use a built-in font like Helvetica, provide font_path, "
            "or install the font in the system."
        )

    if not font_path.exists():
        raise ValueError(f"Font file was not found: {font_path}")

    pdfmetrics.registerFont(TTFont(config.font_name, str(font_path)))


def find_system_font(font_name: str) -> Path | None:
    normalized_name = normalize_font_name(font_name)

    for directory in get_system_font_dirs():
        if not directory.exists():
            continue

        for pattern in ("*.ttf", "*.otf", "*.ttc"):
            for candidate in directory.rglob(pattern):
                if normalize_font_name(candidate.stem) == normalized_name:
                    return candidate

    return None


def normalize_font_name(value: str) -> str:
    return "".join(char for char in value.casefold() if char.isalnum())


def get_system_font_dirs() -> list[Path]:
    directories: list[Path] = []
    home = Path.home()

    if os.name == "nt":
        windir = Path(os.environ.get("WINDIR", "C:/Windows"))
        directories.extend(
            [
                windir / "Fonts",
                home / "AppData/Local/Microsoft/Windows/Fonts",
            ]
        )
    else:
        directories.extend(
            [
                Path("/usr/share/fonts"),
                Path("/usr/local/share/fonts"),
                home / ".fonts",
                home / ".local/share/fonts",
                Path("/Library/Fonts"),
                Path("/System/Library/Fonts"),
            ]
        )

    unique_directories: list[Path] = []
    seen: set[Path] = set()
    for directory in directories:
        if directory not in seen:
            unique_directories.append(directory)
            seen.add(directory)

    return unique_directories


def iter_serials(csv_paths: Iterable[Path], column_name: str | None) -> list[str]:
    all_serials: list[str] = []
    for csv_path in csv_paths:
        all_serials.extend(read_serials_from_csv(csv_path, column_name))
    return all_serials


def generate_pdf(
    config: AppConfig,
    serials: list[str],
    output_path: Path,
    start_position: int,
) -> tuple[int, int]:
    if start_position < 1:
        raise ValueError("start_position must be 1 or greater.")
    if start_position > config.sheet.labels_per_page:
        raise ValueError(
            "start_position exceeds the number of labels on a single sheet."
        )
    if not serials:
        raise ValueError("No serial numbers were loaded from the provided CSV files.")

    template_form = None
    label_width_pt = config.label.width_pt or config.sheet.label_width_pt
    label_height_pt = config.label.height_pt or config.sheet.label_height_pt
    template_width_pt = label_width_pt
    template_height_pt = label_height_pt

    if config.label.template_pdf is not None:
        reader = PdfReader(str(config.label.template_pdf))
        if len(reader.pages) != 1:
            raise ValueError("The label template PDF must contain exactly one page.")

        template_page = pagexobj(reader.pages[0])
        bbox = [float(value) for value in template_page.BBox]
        template_width_pt = bbox[2] - bbox[0]
        template_height_pt = bbox[3] - bbox[1]
        label_width_pt = config.label.width_pt or template_width_pt
        label_height_pt = config.label.height_pt or template_height_pt

    output_path.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(
        str(output_path),
        pagesize=(config.page.width_pt, config.page.height_pt),
    )
    ensure_font_registered(config.label.serial)
    if config.label.template_pdf is not None:
        template_form = makerl(pdf, template_page)
    first_slot_index = start_position - 1
    labels_per_page = config.sheet.labels_per_page
    pages_created = 0

    for index, serial in enumerate(serials):
        absolute_slot = first_slot_index + index
        page_number = absolute_slot // labels_per_page
        slot_index = absolute_slot % labels_per_page

        while pages_created <= page_number:
            if pages_created > 0:
                pdf.showPage()
            pages_created += 1

        row = slot_index // config.sheet.columns
        col = slot_index % config.sheet.columns
        x_pt = config.sheet.left_margin_pt + col * config.sheet.horizontal_pitch_pt
        y_pt = (
            config.page.height_pt
            - config.sheet.top_margin_pt
            - label_height_pt
            - row * config.sheet.vertical_pitch_pt
            + row * config.sheet.vertical_row_compensation_pt
        )

        if template_form is not None:
            pdf.saveState()
            pdf.translate(x_pt, y_pt)
            pdf.scale(
                label_width_pt / template_width_pt,
                label_height_pt / template_height_pt,
            )
            pdf.doForm(template_form)
            pdf.restoreState()

        pdf.saveState()
        pdf.translate(x_pt, y_pt)
        draw_serial(pdf, serial, config.label.serial)
        pdf.restoreState()

    pdf.save()
    return pages_created, labels_per_page


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate printable A4 sheets with serialized labels."
    )
    parser.add_argument(
        "--config",
        type=Path,
        required=True,
        help="Path to the TOML configuration file.",
    )
    parser.add_argument(
        "--serials",
        type=Path,
        nargs="+",
        required=True,
        help="One or more CSV files with serial numbers.",
    )
    parser.add_argument(
        "--column",
        type=str,
        default=None,
        help="CSV column containing serial numbers. Defaults to config value.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("build/labels-output.pdf"),
        help="Where to save the generated PDF.",
    )
    parser.add_argument(
        "--start-position",
        type=int,
        default=1,
        help="1-based sticker slot to start from on the first sheet.",
    )
    return parser


def main() -> int:
    parser = build_argument_parser()
    args = parser.parse_args()

    try:
        config = load_config(args.config.resolve())
        serial_column = args.column or config.serial_column
        serials = iter_serials(args.serials, serial_column)
        pages_created, labels_per_page = generate_pdf(
            config=config,
            serials=serials,
            output_path=args.output.resolve(),
            start_position=args.start_position,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Generated: {args.output.resolve()}")
    print(f"Serials placed: {len(serials)}")
    print(f"Pages created: {pages_created}")
    print(f"Labels per page: {labels_per_page}")
    print(f"Start position: {args.start_position}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
