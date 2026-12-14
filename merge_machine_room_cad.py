from __future__ import annotations

from pathlib import Path

import ezdxf
from ezdxf.addons import Importer
from ezdxf.math import Matrix44

from create_machine_room_full_cabinet_templates import build_document, normalize_blue_to_white
from create_machine_room_templates import HUAWEI, PAGE_WIDTH, ZTE, render_preview


PAGE_GAP = 20.0


def import_modelspace_at(
    source: ezdxf.document.Drawing,
    target: ezdxf.document.Drawing,
    offset_x: float,
) -> None:
    target_msp = target.modelspace()
    existing_ids = {id(entity) for entity in target_msp}
    importer = Importer(source, target)
    importer.import_modelspace()
    importer.finalize()
    transform = Matrix44.translate(offset_x, 0.0, 0.0)
    for entity in target_msp:
        if id(entity) not in existing_ids and offset_x:
            entity.transform(transform)


def build_merged_document() -> ezdxf.document.Drawing:
    target = ezdxf.new("R2007", setup=True)
    target.header["$INSUNITS"] = 4
    target.styles.get("Standard").dxf.font = "simfang.ttf"
    if "CHINESE" not in target.styles:
        target.styles.add("CHINESE", font="simfang.ttf")

    import_modelspace_at(build_document(HUAWEI), target, 0.0)
    import_modelspace_at(build_document(ZTE), target, PAGE_WIDTH + PAGE_GAP)
    normalize_blue_to_white(target)
    return target


def write_outputs(output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    document = build_merged_document()
    stem = "机房OLT完整机柜合并图_华为MA5800H_中兴C600_v1"
    dxf_path = output_dir / f"{stem}.dxf"
    png_path = output_dir / f"{stem}.png"
    document.saveas(dxf_path)
    render_preview(document, png_path)
    return dxf_path, png_path


if __name__ == "__main__":
    for result in write_outputs(Path("outputs/cad_templates_v5_merged/交付")):
        print(result)
