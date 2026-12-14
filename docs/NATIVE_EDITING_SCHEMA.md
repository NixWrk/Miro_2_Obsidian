# Local native-editing schema draft

The canonical v1 schema now recognizes additive localOverrides fields used by
the miro-canvas native import/editor. This is a local tested draft, not a
published version or a converter output change. Original nodes/edges remain
JSON Canvas 1.0; imported Miro evidence under miroSource is never rewritten.

| Field | Contract |
| --- | --- |
| vector | Bounded viewBox, passive numeric contour path paints/transforms, ordered opacity groups, drawing/shape purpose and bounded erasure sweeps |
| image | Original native file; reflection, opacity and normalized rectangular/elliptical crop stored separately |
| opacity | Whole-card opacity in the unit interval |
| groupMembers | Exact bounded unique native-node/independent-line/group IDs; geometry planning refuses cycles and missing members |
| mindmap | Native parent/edge membership, fold state, side and order; editing validates the complete tree |
| collapseStyle | Existing group collapse may keep its compact proxy or retain only its source label |
| excalidrawLinks | Separate editable element and label links. The reader validates each HTTP(S) or named wiki destination before offering navigation. |
| brush.tldrawSavedPressure, brush.tldrawPenRotation | Original packed pen pressure and pen angle. The editor checks the sample count and normalized values before reconstructing a measured contour. |
| nativeCardCorners | Additive boolean: native card container corners when no explicit numeric cornerRadius is authored |

Existing cornerRadius stays numeric; it was not widened to a string union.
Unknown fields remain preservable at every level. Older readers can preserve
unknown additions, but need the updated checked plugin/CLI/MCP to edit them with
these contracts. Reversible previews do not enter the saved document. Original
assets remain byte-exact; new import adapters can resolve attachment references
on a detached target copy and report those changes explicitly.

The schema constrains metadata; the renderer additionally parses passive SVG
path data and refuses scripts, references or unsupported geometry. It never
loads a foreign source-editor runtime. Source formats use native Canvas cards,
file references, text, edges and checked local metadata.

Validation: 18 focused schema tests, complete Python suite 629 passed/one skip
and 224 subtests, Ruff and diff checks pass. The plugin's local draft matches
all mirrored schema/fixture files. Its default published-pin check must remain
failing until an authorized canonical commit is published and the pin refreshed.

Publication requires explicit user authorization under this repository's
AGENTS.md and maintain-miro-2-obsidian skill. Full source-editor parity and
physical Android acceptance are separate incomplete work; publishing this
contract would not assert that they are finished.


Local additive draft (2026-10-12): `mindmapDecoration` discriminates native
boundary/summary/callout/tail dependencies; root IDs, padding, summary placement
and normalized callout offsets are bounded. Native/independent connector
`controlOffsets` retains two relative cubic handles.
The optional `lineCap` on a native edge override or an independent connector
records a `round` or `butt` stroke ending. This is separate from arrowheads.
Absent values preserve the existing defaults. Dotted lines keep round dots. Typed node/image anchors
can retain bounded `offsetU`/`offsetV` outside their base unit-square anchor.
Unknown fields and immutable source evidence survive. These fields support
preview/commit/undo in the plugin; they do not claim full foreign editor parity.
New valid and invalid fixtures exercise this contract. Publication remains pending.

Typography's optional padding object supplies all four sides(top/right/bottom/left), finite0..1000. Native card/editor projection honors authored inset values; unknown padding keys are retained. Local valid/missing-side fixtures cover the additive draft. No publication or pin change.


Local additive draft: `clipChildren` is a boolean on a native frame override. It clips explicitly captured `groupMembers` and descendants using current frame geometry without discarding children or source fields. Native files remain ordinary editable Canvas. Valid/nonboolean fixtures cover the contract; publication remains pending.

`resizeChildren: false` retains native source frame resizing without scaling its captured children. Move and rotation still carry membership; missing retains ordinary group scaling. The local boolean contract is tested and not published.


Native arrangements: optional mindmap.layout is tree/outline/table/fishbone. The chosen arrangement lives on the tree root; native node boxes and edges remain the editable graph. Table is a card arrangement by depth and preorder, not a copy of the source HTML table. Source evidence and unknown membership fields survive arrangement. Adding/reparenting a branch in an explicitly arranged tree recalculates that root's arrangement in the same native history action. Board settings additionally accept an opaque boardBackgroundColor (#RRGGBB) and boardGridVisible boolean; card fill remains separate.


Native vector hatching: localVector.patterns holds at most 32 bounded PNG tiles (positive tile width/height up to 512; data URL up to 65,536 characters). Paths use numeric fillPattern indices 0..31; patternEnabled can temporarily hide the hatch while keeping its data. The native reader additionally validates actual PNG bytes/dimensions, total byte budget and each referenced tile index. It never persists foreign Blob URLs or loads a remote image. Unknown tile/path fields survive; source evidence remains immutable. Valid/remote-invalid fixtures cover the local additive draft. This draft is not yet published or pinned.


LocalOverride.shadow stores at most8 bounded numeric layers with offsetX/offsetY/spread ±1000, blur0..1000, #RRGGBB color, opacity0..1 and optional inset. Optional enabled:false hides paint without discarding layers. Native reader refuses getters/invalid values; unknown layer/record fields survive. Valid/negative-blur fixtures are part of the local additive draft. Publication remains pending.


Draft groupAutoFit boolean: automatic native group bounds are derived from captured members in the same preview/commit; false retains manual geometry. Tldraw groups enable it; source frames remain fixed. Native children, source evidence and unknown fields are preserved. Local draft only; publication/pin remains pending.


Draft settings.nativeCanvasTheme boolean: native JSON/Advanced copies without prior miroCanvas retain Obsidian Canvas board colors in system theme. Explicit background and explicit light/dark choice win. Existing authored metadata is preserved. Canonical local draft only, publication/pin pending.

Local draft adds bounded vector path paintLayer/background|foreground and sameGeometryAs0..4095. Runtime additionally requires an earlier identical command/transform contour; native point insertion/removal/movement edits the complete linked family. Canvas geometry/source remain unchanged. Global paint-layer renderer acceptance is pending; this draft is not published and the pinned release remains unchanged.

Local draft typography.weight preserves exact CSS numeric1..1000, takes precedence over format.bold, survives unrelated edits, and clears on an explicit bold toggle. Legacy fontWeight remains accepted; numeric legacy values can be retained as canonical weight on explicit metadata edits. Source fonts and real glyph availability remain distinct from nominal weight. Native UI/import acceptance pending; no schema publication/pin refresh.

Local draft adds square/filled_square, inverted_triangle/filled_inverted_triangle and bar cap presets. They are local connector/override enums only; miroSource is unchanged. Native captions/geometry/preset editing acceptance is pending. Publication and pin refresh remain unauthorized.

Local strokeStyle:none hides only the shaft; native ends/caption/hit geometry remain. Applies to local line/connector settings, not immutable Miro source styles. Native renderer/input/export acceptance pending.

## Canvas drawing extension fields — local draft, 2026-10-13

nativeColors selects theme-dependent native paint slots for text/fill/border.
Explicit colors remain authoritative. contentScale is a bounded native content
scale0.01–100. Editable vectors support controlled blur0–512 and world/screen
strokeScale; these are numerical owned rendering parameters, not arbitrary SVG
filter or CSS input. Unknown fields remain intact. Publication is still pending.
Source editors are not required after conversion. Focused plugin/runtime and
schema validation gates are recorded by the plugin implementation backlog.
