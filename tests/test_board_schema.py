"""Phase 1a contract: miro2obsidian/schemas/v1/*.schema.json, its fixtures, and the CLI.

These tests check the schema files themselves (they must be valid draft
2020-12), that every fixture under schemas/v1/fixtures/ gets the result its
manifest entry promises, that boards the current converter actually produces
validate against board.schema.json, and the validation CLI's exit codes.
"""

from __future__ import annotations

import copy

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMAS_DIR = REPO_ROOT / "miro2obsidian" / "schemas" / "v1"
FIXTURES_DIR = SCHEMAS_DIR / "fixtures"
CONVERTER_FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"

from Json_2_Canvas.Converter import convert_miro_to_canvas  # noqa: E402
from miro2obsidian import validate as validate_cli  # noqa: E402
from miro2obsidian.schema import (  # noqa: E402
    validate_board,
    validate_canvas_metadata,
    validate_source,
)

SCHEMA_FILE_NAMES = ("board.schema.json", "miro-source.schema.json", "miro-canvas.schema.json")


def _load_json(path: Path):
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _load_manifest() -> list[dict]:
    return _load_json(FIXTURES_DIR / "manifest.json")["fixtures"]


class SchemasAreValidDraft202012(unittest.TestCase):
    def test_imported_freehand_pressure_scale_requires_measured_samples(self) -> None:
        brush = {
            "version": 1,
            "engine": "freehand",
            "box": [224, 39],
            "size": 6.4,
            "color": "#f2f2f2",
            "points": [[0, 0, 0.4], [8, 2, 0.8]],
            "pressureScale": 1.25,
        }

        def issues(**changes):
            return validate_canvas_metadata(
                {"schemaVersion": 1, "localOverrides": {"ink": {"brush": {**brush, **changes}}}}
            )

        self.assertEqual(issues(), [])
        self.assertEqual(issues(points=[[0, 0, 0.4]]), [])
        self.assertTrue(issues(engine="round"))
        self.assertTrue(issues(pressureScale=2))
        self.assertTrue(issues(points=[[0, 0, 0.4], [8, 2]]))

    def test_imported_vector_and_caption_placement(self) -> None:
        vector = {
            "purpose": "shape",
            "layout": "centered-circle",
            "viewBox": [0, 0, 100, 100],
            "paths": [{"d": "M0 0L10 10", "stroke": "#abcdef", "strokeWidth": 1}],
        }
        anchor = {"type": "node", "offsetLocal": {"x": -2, "y": 3}}
        override = {
            "vector": vector,
            "connectorLabelLayout": "fit-body",
            "connectorAnchors": {"from": anchor},
        }
        metadata = {"schemaVersion": 1, "localOverrides": {"a": override}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        for item, key, invalid in [
            (override, "connectorLabelLayout", "other"),
            (anchor, "offsetLocal", {"x": 1}),
            (anchor, "offsetLocal", {"x": 0, "y": 100001}),
            (vector, "layout", "other"),
            (vector, "viewBox", [0, 0, 100, 99]),
        ]:
            previous = item[key]
            item[key] = invalid
            self.assertTrue(validate_canvas_metadata(metadata), key)
            item[key] = previous

    def test_arrow_label_reference_size(self) -> None:
        local = {"tldrawArrowLabelSize": 40}
        metadata = {"schemaVersion": 1, "localOverrides": {"edge": local}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        for bad in ["40", 0, 4097, True, None]:
            with self.subTest(bad=bad):
                local["tldrawArrowLabelSize"] = bad
                self.assertTrue(validate_canvas_metadata(metadata))

    def test_caption_paragraph_mark(self) -> None:
        span = {"start": 2, "end": 3, "marks": {"paragraphBreak": True}}
        rich = {"version": 1, "nativeText": "AB\nCD", "spans": [span]}
        metadata = {"schemaVersion": 1, "localOverrides": {"edge": {"richText": rich}}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        for bad in ["true", 1, None, False]:
            with self.subTest(bad=bad):
                span["marks"] = {"paragraphBreak": bad}
                self.assertTrue(validate_canvas_metadata(metadata))

    def test_native_card_corner_contract(self) -> None:
        for native in [True, False]:
            self.assertEqual(validate_canvas_metadata({"schemaVersion": 1, "localOverrides": {"node": {"nativeCardCorners": native, "cornerRadius": 8, "future": "keep"}}}), [])
        for native in [None, "true", 1, {}]:
            with self.subTest(native=native):
                self.assertTrue(validate_canvas_metadata({"schemaVersion": 1, "localOverrides": {"node": {"nativeCardCorners": native}}}))

    def test_connector_stroke_ends(self) -> None:
        for cap in ("butt", "round", "square", 1, None):
            with self.subTest(cap=cap):
                override = {"connector": {"lineCap": cap, "future": "keep"}}
                errors = validate_canvas_metadata({"schemaVersion": 1, "localOverrides": {"edge": override}})
                self.assertEqual(bool(errors), cap not in ("butt", "round"))

    def test_native_object_opacity_contract(self) -> None:
        for opacity in [0, 0.45, 1]:
            self.assertEqual(validate_canvas_metadata({"schemaVersion": 1, "localOverrides": {"node": {"opacity": opacity, "future": "keep"}}}), [])
        for opacity in [None, "0.5", False, -0.1, 1.1]:
            with self.subTest(opacity=opacity):
                self.assertTrue(validate_canvas_metadata({"schemaVersion": 1, "localOverrides": {"node": {"opacity": opacity}}}))

    def test_exact_group_members_contract(self) -> None:
        metadata = {"schemaVersion": 1, "localOverrides": {"group": {"groupMembers": ["node", "nested-group", "native-edge", "free-line"], "future": "keep"}}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        for members in [None, {}, [""], ["node", "node"], [1]]:
            with self.subTest(members=members):
                metadata["localOverrides"]["group"]["groupMembers"] = members
                self.assertTrue(validate_canvas_metadata(metadata))

    def test_explicit_board_background_contract(self) -> None:
        self.assertEqual(validate_canvas_metadata({"schemaVersion": 1, "settings": {"boardBackgroundColor": "#cbcfd4", "future": True}}), [])
        for value in [None, "transparent", "url(test)", "#12345678", 1]:
            with self.subTest(value=value):
                self.assertTrue(validate_canvas_metadata({"schemaVersion": 1, "settings": {"boardBackgroundColor": value}}))

    def test_native_grid_visibility_contract(self) -> None:
        for value in [True, False]:
            self.assertEqual(validate_canvas_metadata({"schemaVersion": 1, "settings": {"boardGridVisible": value}}), [])
        for value in [None, 1, "false", {}]:
            with self.subTest(value=value):
                self.assertTrue(validate_canvas_metadata({"schemaVersion": 1, "settings": {"boardGridVisible": value}}))

    def test_native_canvas_theme_contract(self) -> None:
        for value in [True, False]:
            self.assertEqual(validate_canvas_metadata({"schemaVersion": 1, "settings": {"nativeCanvasTheme": value, "future": {"keep": True}}}), [])
        for value in [None, 1, "true", {}]:
            self.assertTrue(validate_canvas_metadata({"schemaVersion": 1, "settings": {"nativeCanvasTheme": value}}))

    def test_native_frame_clipping_and_resize_contract(self) -> None:
        metadata = {"schemaVersion": 1, "localOverrides": {"frame": {"groupMembers": ["child"], "clipChildren": True, "resizeChildren": False, "groupAutoFit": True, "future": {"keep": True}}}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        for field in ["clipChildren", "resizeChildren", "groupAutoFit"]:
            for value in [None, 1, "true", {}]:
                with self.subTest(field=field, value=value):
                    invalid = json.loads(json.dumps(metadata))
                    invalid["localOverrides"]["frame"][field] = value
                    self.assertTrue(validate_canvas_metadata(invalid))

    def test_native_mindmap_membership_contract(self) -> None:
        branch = {"parent": "root", "edgeId": "native-edge", "order": 2, "side": "left", "folded": True, "future": {"keep": True}}
        metadata = {"schemaVersion": 1, "localOverrides": {"root": {"mindmap": {"parent": None}}, "child": {"mindmap": branch}}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        for field, value in [("parent", ""), ("edgeId", ""), ("order", -1), ("side", "up"), ("folded", "yes")]:
            with self.subTest(field=field):
                malformed = json.loads(json.dumps(metadata))
                malformed["localOverrides"]["child"]["mindmap"][field] = value
                self.assertTrue(validate_canvas_metadata(malformed))

    def test_native_image_and_group_presentation_contract(self) -> None:
        image = {"flipX": True, "opacity": 0.45, "crop": {"x": 0.2, "y": 0.1, "width": 0.3, "height": 0.6, "circle": True, "future": "keep"}}
        metadata = {"schemaVersion": 1, "localOverrides": {"card": {"image": image}, "group": {"collapseStyle": "label"}}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        image["crop"]["circle"] = "yes"
        self.assertTrue(validate_canvas_metadata(metadata))

    def test_native_vector_contract_preserves_unknown_fields_and_refuses_active_paint(self) -> None:
        geometry = {"viewBox": [0, 0, 100, 80], "paths": [{"d": "M0 0Q50 80 100 0Z", "fill": "#123456", "future": {"keep": True}}]}
        metadata = {"schemaVersion": 1, "localOverrides": {"card": {"vector": geometry}}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        geometry["paths"][0]["fill"] = "url(https://example.test/paint)"
        self.assertTrue(validate_canvas_metadata(metadata))

    def test_native_vector_erasure_contract(self) -> None:
        geometry = {"viewBox": [0, 0, 100, 80], "purpose": "drawing", "paths": [{"d": "M0 0L100 80", "stroke": "black"}],
                    "erasures": [{"points": [30, 0, 30, 80], "radius": 10, "transform": [1, 0, 0, 1, 0, 0], "future": "keep"}]}
        metadata = {"schemaVersion": 1, "localOverrides": {"ink": {"vector": geometry}}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        geometry["erasures"][0]["radius"] = 0
        self.assertTrue(validate_canvas_metadata(metadata))
        geometry["erasures"][0]["radius"] = 10
        geometry["purpose"] = "script"
        self.assertTrue(validate_canvas_metadata(metadata))

    def test_every_schema_file_is_a_valid_draft_2020_12_schema(self) -> None:
        for name in SCHEMA_FILE_NAMES:
            schema = _load_json(SCHEMAS_DIR / name)
            with self.subTest(schema=name):
                Draft202012Validator.check_schema(schema)

    def test_every_schema_declares_a_stable_versioned_id(self) -> None:
        for name in SCHEMA_FILE_NAMES:
            schema = _load_json(SCHEMAS_DIR / name)
            with self.subTest(schema=name):
                self.assertIn("$id", schema)
                self.assertTrue(schema["$id"].endswith("/v1/" + name))


class FixturesMatchTheManifest(unittest.TestCase):
    def test_every_fixture_gets_the_result_its_manifest_entry_promises(self) -> None:
        manifest = _load_manifest()
        self.assertGreaterEqual(len(manifest), 13, "the manifest should list every fixture on disk")

        for entry in manifest:
            fixture_path = FIXTURES_DIR / entry["path"]
            with self.subTest(fixture=entry["id"]):
                self.assertTrue(fixture_path.is_file(), f"fixture file missing: {fixture_path}")
                document = _load_json(fixture_path)

                board_issues = validate_board(document)
                expected_board = entry["board_schema"]
                actual_board = "invalid" if board_issues else "valid"
                self.assertEqual(actual_board, expected_board, f"board.schema.json issues: {board_issues}")

                expected_source = entry["miro_source_schema"]
                if expected_source == "not_applicable":
                    self.assertNotIn("miroSource", document)
                else:
                    source_issues = validate_source(document["miroSource"])
                    actual_source = "invalid" if source_issues else "valid"
                    self.assertEqual(actual_source, expected_source, f"miro-source.schema.json issues: {source_issues}")

                expected_canvas = entry["miro_canvas_schema"]
                if expected_canvas == "not_applicable":
                    self.assertNotIn("miroCanvas", document)
                else:
                    canvas_issues = validate_canvas_metadata(document["miroCanvas"])
                    actual_canvas = "invalid" if canvas_issues else "valid"
                    self.assertEqual(actual_canvas, expected_canvas, f"miro-canvas.schema.json issues: {canvas_issues}")

    def test_every_fixture_file_on_disk_is_listed_in_the_manifest(self) -> None:
        manifest_paths = {entry["path"] for entry in _load_manifest()}
        on_disk = {
            str(path.relative_to(FIXTURES_DIR)).replace("\\", "/")
            for path in FIXTURES_DIR.glob("*/*.canvas")
        }
        self.assertEqual(on_disk, manifest_paths)


class NativeMindmapLayoutSchema(unittest.TestCase):
    def test_known_modes_validate_and_unknown_mode_is_rejected(self) -> None:
        document = _load_json(FIXTURES_DIR / "valid" / "mindmap-decorations.canvas")
        for mode in ("tree", "outline", "table", "fishbone"):
            with self.subTest(mode=mode):
                document["miroCanvas"]["localOverrides"]["a"]["mindmap"]["layout"] = mode
                self.assertEqual(validate_board(document), [])
        document["miroCanvas"]["localOverrides"]["a"]["mindmap"]["layout"] = "unknown"
        self.assertTrue(validate_board(document))


class NativeVectorPatternSchema(unittest.TestCase):
    def test_local_png_pattern_validates_and_remote_or_unbounded_tiles_fail(self) -> None:
        document = _load_json(FIXTURES_DIR / "valid" / "vector-pattern.canvas")
        self.assertEqual(validate_board(document), [])
        vector = document["miroCanvas"]["localOverrides"]["pattern"]["vector"]
        tile = vector["patterns"][0]
        original = dict(tile)
        for field, value in (("dataURL", "https://example.invalid/tile.png"), ("width", 0), ("height", 513)):
            with self.subTest(field=field):
                tile.update(original)
                tile[field] = value
                self.assertTrue(validate_board(document))
        tile.update(original)
        vector["paths"][0]["fillPattern"] = 32
        self.assertTrue(validate_board(document))
        vector["paths"][0]["fillPattern"] = 0
        vector["patternEnabled"] = "yes"
        self.assertTrue(validate_board(document))


class ConverterOutputMatchesTheBoardSchema(unittest.TestCase):
    """Real converter output, not just hand-written fixtures, must validate."""

    def _convert(self, fixture_name: str) -> dict:
        fixture_dir = CONVERTER_FIXTURES_DIR / fixture_name
        with tempfile.TemporaryDirectory(prefix=f"schema_check_{fixture_name}_") as tmp:
            work_dir = Path(tmp)
            input_path = work_dir / "input.miro.json"
            shutil.copy2(fixture_dir / "input.miro.json", input_path)

            src_files = fixture_dir / "input.miro_files"
            if src_files.exists():
                shutil.copytree(src_files, work_dir / "input.miro_files")

            vault_root = work_dir / "vault"
            target_dir = vault_root / "MIRO2OBSIDIAN"
            target_dir.mkdir(parents=True)

            canvas_path = convert_miro_to_canvas(
                str(input_path),
                str(target_dir),
                str(vault_root),
                scale=1.0,
                min_font_px=8,
                theme="dark",
                text_style_mode="miro",
            )
            return _load_json(Path(canvas_path))

    def test_basic_text_board_validates(self) -> None:
        document = self._convert("basic_text")
        issues = validate_board(document)
        self.assertEqual(issues, [], f"issues: {[str(i) for i in issues]}")

    def test_mindmap_node_tree_board_validates(self) -> None:
        document = self._convert("mindmap_node_tree")
        issues = validate_board(document)
        self.assertEqual(issues, [], f"issues: {[str(i) for i in issues]}")


class ValidateCliExitCodes(unittest.TestCase):
    def test_exits_zero_for_a_valid_board(self) -> None:
        path = FIXTURES_DIR / "valid" / "plugin-authored-board.canvas"
        self.assertEqual(validate_cli.main([str(path)]), 0)

    def test_exits_non_zero_for_an_invalid_board(self) -> None:
        path = FIXTURES_DIR / "invalid" / "edge-bad-side.canvas"
        self.assertEqual(validate_cli.main([str(path)]), 1)

    def test_exits_non_zero_for_a_missing_file(self) -> None:
        self.assertEqual(validate_cli.main([str(FIXTURES_DIR / "no-such-file.canvas")]), 1)

    def test_exits_non_zero_with_no_arguments(self) -> None:
        self.assertEqual(validate_cli.main([]), 2)

    def test_validates_every_fixture_in_one_call(self) -> None:
        valid_paths = [str(p) for p in (FIXTURES_DIR / "valid").glob("*.canvas")]
        invalid_paths = [str(p) for p in (FIXTURES_DIR / "invalid").glob("*.canvas")]
        self.assertEqual(validate_cli.main(valid_paths), 0)
        self.assertEqual(validate_cli.main(invalid_paths), 1)


class ScaledTypographyContract(unittest.TestCase):
    def test_keeps_scaled_source_font_sizes_in_the_bounded_contract(self) -> None:
        for font_size in (0.052, 2.6, 18.125, 416, 3328, 4096):
            metadata = {"schemaVersion": 1, "localOverrides": {"card": {"typography": {"fontSize": font_size}}}}
            self.assertEqual(validate_canvas_metadata(metadata), [], font_size)
        for font_size in (0, -1, 0.009, 4097):
            metadata = {"schemaVersion": 1, "localOverrides": {"card": {"typography": {"fontSize": font_size}}}}
            self.assertTrue(validate_canvas_metadata(metadata), font_size)


class VectorPaintLayerContract(unittest.TestCase):
    def test_bounds_paint_layers_and_earlier_geometry_references(self) -> None:
        base = {"viewBox": [0, 0, 100, 40], "paths": [
            {"d": "M20 20L80 20", "paintLayer": "background"},
            {"d": "M20 20L80 20", "paintLayer": "foreground", "sameGeometryAs": 0},
        ]}
        metadata = {"schemaVersion": 1, "localOverrides": {"marker": {"vector": base}}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        for field, bad in (("paintLayer", "middle"), ("sameGeometryAs", -1), ("sameGeometryAs", 4096)):
            malformed = copy.deepcopy(metadata)
            malformed["localOverrides"]["marker"]["vector"]["paths"][1][field] = bad
            self.assertTrue(validate_canvas_metadata(malformed), (field, bad))


class ExactFontWeightContract(unittest.TestCase):
    def test_bounds_numeric_css_weights_without_replacing_bold(self) -> None:
        for weight in (1, 500, 625.5, 1000):
            metadata = {"schemaVersion": 1, "localOverrides": {"card": {"typography": {"weight": weight, "format": {"bold": False}}}}}
            self.assertEqual(validate_canvas_metadata(metadata), [], weight)
        for weight in (0, 1001, "500; color:red"):
            metadata = {"schemaVersion": 1, "localOverrides": {"card": {"typography": {"weight": weight}}}}
            self.assertTrue(validate_canvas_metadata(metadata), weight)


if __name__ == "__main__":
    unittest.main()


def test_native_arrow_caps_are_additive_local_metadata():
    for cap in ('square', 'filled_square', 'inverted_triangle', 'filled_inverted_triangle', 'bar'):
        metadata = {"schemaVersion": 1, "localOverrides": {"line": {"connector": {"startCap": cap, "endCap": cap}}}}
        assert validate_canvas_metadata(metadata) == []


class ImportedEditingContract(unittest.TestCase):
    def test_external_and_wiki_targets_stay_separate_from_card_text(self) -> None:
        card = {"excalidrawLinks": {"element": "[[Map#^topic|Title]]", "label": "https://example.org/"}}
        metadata = {"schemaVersion": 1, "localOverrides": {"card": card}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        for bad in ({}, {"href": "https://example.org/"}, {"element": "[[#here]]"}, {"label": "file://local"}):
            self.assertTrue(validate_canvas_metadata({**metadata, "localOverrides": {"card": {"excalidrawLinks": bad}}}))

    def test_saved_pen_pressure_bounds_account_for_binary16_drift(self) -> None:
        brush = {
            "version": 1, "engine": "freehand", "box": [100, 100], "points": [[0, 0, 0], [1, 2, 1]],
            "size": 6.4, "color": "#001122", "tldrawSavedPressure": [-0.00026, 1.25], "tldrawPenRotation": 0.1,
        }
        metadata = {"schemaVersion": 1, "localOverrides": {"ink": {"brush": brush}}}
        self.assertEqual(validate_canvas_metadata(metadata), [])
        for bad in ([], [-0.006], [1.256], ["0.1"]):
            brush["tldrawSavedPressure"] = bad
            self.assertTrue(validate_canvas_metadata(metadata))
