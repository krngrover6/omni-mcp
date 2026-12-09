"""click_python: "which Python would have done what my clicks just did?" (read-only).

click_snapshot remembers the layers; after the clicks, click_changes shows the .usda lines and click_python writes the
USD Python that makes the same change, one small block per change, ready for Script Editor. The exam asks both ways
(click <-> .usda <-> Python), so every click becomes practice.

It compares the layer specs before/after (not the text): new prims -> UsdGeom.Cube.Define / stage.DefinePrim /
OverridePrim, metadata -> SetKind / SetActive / SetInstanceable / AddReference / AddPayload / ApplyAPI /
SetVariantSelection, attributes -> the schema getter when the prim's schema has one (UsdGeom.Cube(prim).GetSizeAttr())
else GetAttribute / CreateAttribute(Sdf.ValueTypeNames.X), transform ops -> Xformable.AddTranslateOp etc. (only when no
other layer already has that op), time samples -> Set(value, time), material:binding -> MaterialBindingAPI.Bind,
relationships -> SetTargets / AddTarget, removed things -> RemovePrim / RemoveProperty / ClearAtTime. A layer that is
not the edit target gets a `with Usd.EditContext(...)` block. Variant contents are noted, not translated.
"""
from __future__ import annotations

import importlib
import re
from typing import Any

MAX_ARRAY = 12
MAX_SAMPLES = 20
_MODULES = ("UsdGeom", "UsdLux", "UsdShade", "UsdPhysics", "UsdSkel", "UsdRender", "UsdVol", "UsdMedia", "UsdUI",
            "UsdProc", "PhysxSchema", "Usd")
_OP_DEFAULT_PRECISION = {"translate": "Double", "transform": "Double"}
_SKIP_META = {"specifier", "typeName"}


class _Code:
    def __init__(self) -> None:
        self.modules: set[str] = set()
        self.items: list[dict[str, Any]] = []

    def use(self, *modules: str) -> None:
        self.modules.update(modules)

    def add(self, prim: str, what: str, lines: list[str]) -> None:
        self.items.append({"prim": prim, "what": what, "python": "\n".join(lines)})


def _schema_class(type_name: str) -> tuple[str, str, Any] | None:
    from pxr import Usd

    if not type_name:
        return None
    tf_type = Usd.SchemaRegistry.GetTypeFromSchemaTypeName(type_name)
    full = tf_type.typeName if tf_type and not tf_type.isUnknown else ""
    for module_name in _MODULES:
        if full.startswith(module_name) and len(full) > len(module_name):
            try:
                module = importlib.import_module(f"pxr.{module_name}")
            except ImportError:
                continue
            cls = getattr(module, full[len(module_name):], None)
            if cls is not None:
                return module_name, full[len(module_name):], cls
    return None


def _getter(prim: Any, name: str) -> tuple[str, str] | None:
    """('UsdGeom.Cube(prim)', 'GetSizeAttr') when a schema of the prim offers a getter for exactly this attribute."""
    parts = name.split(":")
    candidates = ["".join(p[:1].upper() + p[1:] for p in parts), parts[-1][:1].upper() + parts[-1][1:]]
    schemas = [str(prim.GetTypeName())] + [str(s) for s in prim.GetAppliedSchemas() if ":" not in str(s)]
    for schema in schemas:
        found = _schema_class(schema)
        if not found:
            continue
        module_name, class_name, cls = found
        for candidate in candidates:
            method = f"Get{candidate}Attr"
            if hasattr(cls, method):
                try:
                    attr = getattr(cls(prim), method)()
                except Exception:  # noqa: BLE001 - some schemas refuse odd prims
                    continue
                if attr and attr.GetName() == name:
                    return f"{module_name}.{class_name}(prim)", method
    return None


_TYPE_NAMES: dict[str, str] = {}


def _value_type_name(type_name: Any) -> str:
    from pxr import Sdf

    key = str(type_name)
    if not _TYPE_NAMES:
        for attr in dir(Sdf.ValueTypeNames):
            if attr[:1].isupper():
                value = getattr(Sdf.ValueTypeNames, attr)
                if isinstance(value, Sdf.ValueTypeName):
                    _TYPE_NAMES.setdefault(str(value), attr)
    return f"Sdf.ValueTypeNames.{_TYPE_NAMES.get(key, 'Token')}"


def _num(value: Any, short: bool) -> str:
    return format(float(value), ".6g") if short else repr(float(value))


def _py(value: Any, code: _Code) -> str | None:
    """Python source for a USD value, or None when it is too long to print."""
    from pxr import Sdf

    if value is None:
        return "None"
    if isinstance(value, bool):
        return repr(value)
    if isinstance(value, (int, float, str)):
        return repr(value)
    if isinstance(value, Sdf.AssetPath):
        code.use("Sdf")
        return f"Sdf.AssetPath({value.path!r})"
    if isinstance(value, Sdf.Path):
        return repr(str(value))
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            text = _py(item, code)
            if text is None:
                return None
            parts.append(f"{key!r}: {text}")
        return "{" + ", ".join(parts) + "}"
    kind = type(value).__name__
    module = type(value).__module__ or ""
    if "Gf" in module.split("."):
        code.use("Gf")
        if kind.startswith("Vec"):
            short = kind.endswith(("f", "h"))
            return f"Gf.{kind}({', '.join(_num(c, short) for c in value)})"
        return repr(value) if repr(value).startswith("Gf.") else f"Gf.{repr(value)}"
    if "Vt" in module.split(".") or hasattr(value, "__len__"):
        items = list(value)
        if len(items) > MAX_ARRAY:
            return None
        texts = [_py(item, code) for item in items]
        if any(t is None for t in texts):
            return None
        return "[" + ", ".join(texts) + "]"
    return repr(value)


def _set_line(target: str, value: Any, code: _Code, time: Any = None) -> str:
    from pxr import Sdf

    if isinstance(value, Sdf.ValueBlock) or type(value).__name__ == "ValueBlock":
        return f"{target}.Block()"
    text = _py(value, code)
    if text is None:
        size = len(value) if hasattr(value, "__len__") else "?"
        return f"# {target}.Set(...)  <- {size} values, too long to print here (see click_changes)"
    return f"{target}.Set({text}{'' if time is None else f', {time:g}'})"


def _specs(layer: Any) -> tuple[dict[str, Any], dict[str, Any], int]:
    from pxr import Sdf

    prims: dict[str, Any] = {}
    props: dict[str, Any] = {}
    variants = [0]

    def visit(path: Any) -> None:
        if path.ContainsPrimVariantSelection():
            variants[0] += 1
        elif path.IsPrimPath():
            prims[str(path)] = layer.GetPrimAtPath(path)
        elif path.IsPropertyPath() and not path.IsTargetPath():
            spec = layer.GetPropertyAtPath(path)
            if spec is not None:
                props[str(path)] = spec

    layer.Traverse(Sdf.Path.absoluteRootPath, visit)
    return prims, props, variants[0]


def _info(spec: Any) -> dict[str, Any]:
    return {key: spec.GetInfo(key) for key in spec.ListInfoKeys()} if spec is not None else {}


def _list_items(listop: Any) -> tuple[list[Any], list[Any], list[Any]]:
    """(added-at-front/explicit, appended, deleted) items of a list op."""
    if listop is None:
        return [], [], []
    front = list(listop.explicitItems) + list(listop.prependedItems) + list(getattr(listop, "addedItems", []))
    return front, list(listop.appendedItems), list(listop.deletedItems)


def _new(after: list[Any], before: list[Any]) -> list[Any]:
    return [item for item in after if item not in before]


def _ref_line(prim_var: str, item: Any, kind: str, appended: bool, code: _Code, remove: bool = False) -> str:
    method = {"references": "GetReferences", "payload": "GetPayloads"}[kind]
    noun = "Reference" if kind == "references" else "Payload"
    if remove:
        code.use("Sdf")
        args = f"{item.assetPath!r}" + (f", {str(item.primPath)!r}" if not item.primPath.isEmpty else "")
        return f"{prim_var}.{method}().Remove{noun}(Sdf.{noun}({args}))"
    if kind == "references" and not item.assetPath:
        return f"{prim_var}.GetReferences().AddInternalReference({str(item.primPath)!r})"
    args = repr(item.assetPath)
    if not item.primPath.isEmpty:
        args += f", {str(item.primPath)!r}"
    if appended:
        code.use("Usd")
        args += ", position=Usd.ListPositionBackOfAppendList"
    return f"{prim_var}.{method}().Add{noun}({args})"


def _meta(path: str, key: str, old: Any, new: Any, code: _Code, binding_prims: set[str]) -> None:
    if key in ("references", "payload"):
        old_front, old_back, old_del = _list_items(old)
        front, back, deleted = _list_items(new)
        lines = [_ref_line("prim", i, key, False, code) for i in _new(front, old_front)]
        lines += [_ref_line("prim", i, key, True, code) for i in _new(back, old_back)]
        lines += [_ref_line("prim", i, key, False, code, remove=True) for i in _new(deleted, old_del)]
        if lines:
            code.add(path, f"{'reference' if key == 'references' else 'payload'} arc changed", lines)
        return
    if key in ("inheritPaths", "specializes"):
        method, add = ("GetInherits", "AddInherit") if key == "inheritPaths" else ("GetSpecializes", "AddSpecialize")
        old_front, old_back, _ = _list_items(old)
        front, back, _ = _list_items(new)
        lines = [f"prim.{method}().{add}({str(i)!r})" for i in _new(front + back, old_front + old_back)]
        if lines:
            code.add(path, f"{'inherit' if key == 'inheritPaths' else 'specialize'} arc added", lines)
        return
    if key == "apiSchemas":
        old_front, old_back, old_del = _list_items(old)
        front, back, deleted = _list_items(new)
        lines = []
        for item in _new(front + back, old_front + old_back):
            if str(item) == "MaterialBindingAPI" and path in binding_prims:
                continue
            name, _, instance = str(item).partition(":")
            lines.append(f"prim.ApplyAPI({name!r}" + (f", {instance!r})" if instance else ")"))
        for item in _new(deleted, old_del):
            name, _, instance = str(item).partition(":")
            lines.append(f"prim.RemoveAPI({name!r}" + (f", {instance!r})" if instance else ")"))
        if lines:
            code.add(path, "API schema applied/removed", lines)
        return
    if key == "variantSelection":
        old, new = dict(old or {}), dict(new or {})
        lines = [f"prim.GetVariantSet({k!r}).SetVariantSelection({v!r})" for k, v in new.items() if old.get(k) != v]
        lines += [f"prim.GetVariantSet({k!r}).ClearVariantSelection()" for k in old if k not in new]
        if lines:
            code.add(path, "variant selection changed", lines)
        return
    if key == "variantSetNames":
        front, back, _ = _list_items(new)
        old_front, old_back, _ = _list_items(old)
        lines = [f"prim.GetVariantSets().AddVariantSet({str(n)!r})" for n in _new(front + back, old_front + old_back)]
        if lines:
            code.add(path, "variant set added (its options live in variant blocks: see click_changes)", lines)
        return
    if key in ("customData", "assetInfo"):
        method = "SetCustomDataByKey" if key == "customData" else "SetAssetInfoByKey"
        old, new = dict(old or {}), dict(new or {})
        lines = []
        for k, v in new.items():
            if old.get(k) != v:
                text = _py(v, code)
                lines.append(f"prim.{method}({k!r}, {text})" if text is not None else f"# {k}: value too long")
        lines += [f"prim.Clear{'CustomData' if key == 'customData' else 'AssetInfo'}ByKey({k!r})"
                  for k in old if k not in new]
        if lines:
            code.add(path, f"{key} changed", lines)
        return
    simple = {"kind": ("Usd.ModelAPI(prim).SetKind({v})", "Usd"), "active": ("prim.SetActive({v})", ""),
              "instanceable": ("prim.SetInstanceable({v})", ""), "hidden": ("prim.SetHidden({v})", ""),
              "displayName": ("prim.SetDisplayName({v})", ""), "documentation": ("prim.SetDocumentation({v})", "")}
    if key in simple:
        template, module = simple[key]
        if module:
            code.use(module)
        if new is None:
            code.add(path, f"{key} cleared", [f"prim.ClearMetadata({key!r})"])
        else:
            code.add(path, f"{key} = {new}", [template.format(v=_py(new, code))])
        return
    if key in ("primOrder", "propertyOrder"):
        code.add(path, f"{key} changed (order of children/properties)", [f"# {key}: reorder, rarely written by hand"])
        return
    text = _py(new, code) if new is not None else None
    if new is None:
        code.add(path, f"metadata {key} cleared", [f"prim.ClearMetadata({key!r})"])
    elif text is not None:
        code.add(path, f"metadata {key} changed", [f"prim.SetMetadata({key!r}, {text})"])


def _existed_elsewhere(stage: Any, prop_path: str, layer: Any) -> bool:
    from pxr import Sdf

    prop = stage.GetPropertyAtPath(Sdf.Path(prop_path))
    if not prop:
        return False
    try:
        stack = prop.GetPropertyStack()
    except Exception:  # noqa: BLE001
        return False
    return any(spec.layer != layer for spec in stack)


def _xform_block(stage: Any, path: str, layer: Any, old_props: dict[str, Any], new_props: dict[str, Any],
                 code: _Code, names: list[str]) -> set[str]:
    """Transform ops of one prim; returns the property names handled."""
    from pxr import Sdf

    ops = [n for n in names if n.startswith("xformOp:")]
    order_path = f"{path}.xformOpOrder"
    if not ops and order_path not in new_props and order_path not in old_props:
        return set()
    lines: list[str] = []
    added: list[str] = []
    new_order_spec = new_props.get(order_path)
    new_order = [str(t) for t in (new_order_spec.default or [])] if new_order_spec is not None and \
        new_order_spec.HasDefaultValue() else None
    sequence = sorted(ops, key=lambda n: (new_order.index(n) if new_order and n in new_order else 999, n))
    for name in sequence:
        prop_path = f"{path}.{name}"
        new_spec, old_spec = new_props.get(prop_path), old_props.get(prop_path)
        if new_spec is None:
            lines.append(f"prim.RemoveProperty({name!r})")
            continue
        fresh = old_spec is None and not _existed_elsewhere(stage, prop_path, layer)
        target = f"prim.GetAttribute({name!r})"
        if fresh:
            parts = name.split(":")
            op_type = parts[1]
            precision = {"double": "Double", "float": "Float", "half": "Half"}.get(
                re.sub(r"[0-9].*$", "", str(new_spec.typeName)).replace("matrix", "double").replace("quat", "") or
                "double", "Double")
            if str(new_spec.typeName).startswith("quat"):
                precision = {"quatd": "Double", "quatf": "Float", "quath": "Half"}.get(str(new_spec.typeName), "Float")
            args = []
            if precision != _OP_DEFAULT_PRECISION.get(op_type, "Float"):
                args.append(f"UsdGeom.XformOp.Precision{precision}")
            if len(parts) > 2:
                args.append(f"opSuffix={':'.join(parts[2:])!r}")
            method = f"Add{op_type[:1].upper()}{op_type[1:]}Op"
            variable = re.sub(r"[^A-Za-z0-9]", "_", ":".join(parts[1:]))
            lines.append(f"{variable} = xformable.{method}({', '.join(args)})")
            target = variable
            added.append(name)
        if new_spec.HasDefaultValue() and (old_spec is None or not old_spec.HasDefaultValue()
                                           or old_spec.default != new_spec.default):
            lines.append(_set_line(target, new_spec.default, code))
        lines.extend(_sample_lines(layer, prop_path, old_spec, target, code))
    if new_order is not None:
        old_spec = old_props.get(order_path)
        old_order = [str(t) for t in (old_spec.default or [])] if old_spec is not None and old_spec.HasDefaultValue() \
            else None
        if old_order is None:
            prop = stage.GetPropertyAtPath(Sdf.Path(order_path))
            weaker = [s for s in (prop.GetPropertyStack() if prop else []) if s.layer != layer and s.HasDefaultValue()]
            old_order = [str(t) for t in (weaker[0].default or [])] if weaker else []
        if old_order + added != new_order:
            entries = []
            for name in new_order:
                inverse = name.startswith("!invert!")
                base = name[len("!invert!"):] if inverse else name
                entries.append(f"UsdGeom.XformOp(prim.GetAttribute({base!r}){', True' if inverse else ''})")
            lines.append("xformable.SetXformOpOrder([" + ", ".join(entries) + "])")
    elif order_path in old_props:
        lines.append("prim.RemoveProperty('xformOpOrder')")
    if lines:
        code.use("UsdGeom")
        code.add(path, "transform (xformOps) changed", ["xformable = UsdGeom.Xformable(prim)"] + lines)
    return set(ops) | {"xformOpOrder"}


def _sample_lines(layer: Any, prop_path: str, old_spec: Any, target: str, code: _Code) -> list[str]:
    from pxr import Sdf

    path = Sdf.Path(prop_path)
    new_times = list(layer.ListTimeSamplesForPath(path))
    old_layer = old_spec.layer if old_spec is not None else None
    old_times = list(old_layer.ListTimeSamplesForPath(path)) if old_layer is not None else []
    lines = []
    changed = [t for t in new_times if t not in old_times or
               old_layer.QueryTimeSample(path, t) != layer.QueryTimeSample(path, t)]
    for time in changed[:MAX_SAMPLES]:
        lines.append(_set_line(target, layer.QueryTimeSample(path, time), code, time))
    if len(changed) > MAX_SAMPLES:
        lines.append(f"# ... and {len(changed) - MAX_SAMPLES} more keys (same pattern)")
    lines += [f"{target}.ClearAtTime({t:g})" for t in old_times if t not in new_times]
    return lines


def _attr_block(stage: Any, prim: Any, path: str, name: str, layer: Any, old_spec: Any, new_spec: Any,
                code: _Code) -> None:
    from pxr import Sdf

    prop_path = f"{path}.{name}"
    if new_spec is None:
        code.add(path, f"attribute {name} removed from this layer", [f"prim.RemoveProperty({name!r})"])
        return
    getter = _getter(prim, name) if prim else None
    fresh = old_spec is None and not _existed_elsewhere(stage, prop_path, layer)
    lines: list[str] = []
    if getter:
        code.use(getter[0].split(".")[0])
        target = f"{getter[0]}.{getter[1]}()"
    elif fresh and name.startswith("primvars:") and not name.endswith(":indices"):
        code.use("UsdGeom", "Sdf")
        interpolation = new_spec.GetInfo("interpolation") if new_spec.HasInfo("interpolation") else None
        args = f"{name[len('primvars:'):]!r}, {_value_type_name(new_spec.typeName)}"
        if interpolation:
            args += f", {str(interpolation)!r}"
        lines.append(f"primvar = UsdGeom.PrimvarsAPI(prim).CreatePrimvar({args})")
        target = "primvar"
    elif fresh:
        code.use("Sdf")
        args = f"{name!r}, {_value_type_name(new_spec.typeName)}, custom={bool(new_spec.custom)}"
        if new_spec.variability == Sdf.VariabilityUniform:
            args += ", variability=Sdf.VariabilityUniform"
        lines.append(f"attr = prim.CreateAttribute({args})")
        target = "attr"
    else:
        target = f"prim.GetAttribute({name!r})"
    if new_spec.HasDefaultValue():
        if old_spec is None or not old_spec.HasDefaultValue() or old_spec.default != new_spec.default:
            lines.append(_set_line(target, new_spec.default, code))
    elif old_spec is not None and old_spec.HasDefaultValue():
        lines.append(f"{target}.ClearDefault()")
    lines.extend(_sample_lines(layer, prop_path, old_spec, target, code))
    old_front = _list_items(old_spec.connectionPathList)[0] if old_spec is not None else []
    for source in _new(_list_items(new_spec.connectionPathList)[0], old_front):
        lines.append(f"{target}.AddConnection({str(source)!r})")
    for key in ("interpolation", "displayName", "displayGroup", "hidden", "colorSpace"):
        new_value = new_spec.GetInfo(key) if new_spec.HasInfo(key) else None
        old_value = old_spec.GetInfo(key) if old_spec is not None and old_spec.HasInfo(key) else None
        if new_value != old_value and new_value is not None and not (key == "interpolation" and target == "primvar"):
            lines.append(f"{target}.SetMetadata({key!r}, {_py(new_value, code)})")
    if lines:
        what = f"attribute {name} " + ("created" if fresh else "set")
        code.add(path, what, lines)


def _rel_block(path: str, name: str, old_spec: Any, new_spec: Any, code: _Code) -> None:
    if new_spec is None:
        code.add(path, f"relationship {name} removed from this layer", [f"prim.RemoveProperty({name!r})"])
        return
    front, back, deleted = _list_items(new_spec.targetPathList)
    old_front, old_back, old_del = _list_items(old_spec.targetPathList) if old_spec is not None else ([], [], [])
    if name == "material:binding" and (front or back):
        code.use("UsdShade")
        target = str((front + back)[0])
        code.add(path, f"material bound: {target}",
                 [f"UsdShade.MaterialBindingAPI.Apply(prim).Bind(UsdShade.Material(stage.GetPrimAtPath({target!r})))"])
        return
    explicit = list(new_spec.targetPathList.explicitItems) if new_spec.targetPathList.isExplicit else None
    lines = []
    if explicit is not None:
        lines.append(f"prim.CreateRelationship({name!r}).SetTargets({[str(t) for t in explicit]!r})")
    else:
        lines += [f"prim.CreateRelationship({name!r}).AddTarget({str(t)!r})" for t in _new(front + back,
                                                                                        old_front + old_back)]
        lines += [f"prim.GetRelationship({name!r}).RemoveTarget({str(t)!r})" for t in _new(deleted, old_del)]
    if lines:
        code.add(path, f"relationship {name} changed", lines)


def _define_line(path: str, spec: Any, code: _Code) -> str:
    from pxr import Sdf

    if spec.specifier == Sdf.SpecifierOver:
        return f"prim = stage.OverridePrim({path!r})"
    if spec.specifier == Sdf.SpecifierClass:
        return f"prim = stage.CreateClassPrim({path!r})"
    found = _schema_class(str(spec.typeName))
    if found and found[0] != "Usd":
        code.use(found[0])
        return f"prim = {found[0]}.{found[1]}.Define(stage, {path!r}).GetPrim()"
    return f"prim = stage.DefinePrim({path!r}" + (f", {str(spec.typeName)!r})" if spec.typeName else ")")


def layer_python(stage: Any, old_layer: Any, layer: Any) -> dict[str, Any]:
    """Python items for the changes from old_layer to layer (both Sdf layers), using the stage for schema lookups."""
    from pxr import Sdf

    code = _Code()
    old_prims, old_props, old_variants = _specs(old_layer)
    new_prims, new_props, new_variants = _specs(layer)
    binding_prims = {p.rsplit(".", 1)[0] for p, s in new_props.items()
                     if p.endswith(".material:binding") and isinstance(s, Sdf.RelationshipSpec)}
    prop_names: dict[str, set[str]] = {}
    for prop_path in list(new_props) + list(old_props):
        owner, _, prop_name = prop_path.rpartition(".")
        prop_names.setdefault(owner, set()).add(prop_name)
    touched = sorted(set(new_prims) | {p.rsplit(".", 1)[0] for p in list(new_props) + list(old_props)},
                     key=lambda p: (p.count("/"), p))
    for path in touched:
        before_items = len(code.items)
        new_spec, old_spec = new_prims.get(path), old_prims.get(path)
        if new_spec is None and path not in new_prims and path in old_prims:
            continue
        if new_spec is not None and (old_spec is None or old_spec.specifier != new_spec.specifier or
                                     old_spec.typeName != new_spec.typeName):
            kind = {Sdf.SpecifierDef: "defined", Sdf.SpecifierOver: "over (change only)",
                    Sdf.SpecifierClass: "class"}.get(new_spec.specifier, "defined")
            code.add(path, f"prim {kind}" + (f" as {new_spec.typeName}" if new_spec.typeName else ""),
                     [_define_line(path, new_spec, code)])
        old_info, new_info = _info(old_spec), _info(new_spec)
        for key in sorted(set(old_info) | set(new_info)):
            if key in _SKIP_META or old_info.get(key) == new_info.get(key):
                continue
            _meta(path, key, old_info.get(key), new_info.get(key), code, binding_prims)
        prim = stage.GetPrimAtPath(path)
        names = sorted(prop_names.get(path, ()))
        handled = _xform_block(stage, path, layer, old_props, new_props, code, names)
        for name in names:
            if name in handled:
                continue
            prop_path = f"{path}.{name}"
            new_prop, old_prop = new_props.get(prop_path), old_props.get(prop_path)
            if new_prop is not None and old_prop is not None and _same_prop(old_layer, layer, prop_path, old_prop,
                                                                             new_prop):
                continue
            spec = new_prop if new_prop is not None else old_prop
            if isinstance(spec, Sdf.RelationshipSpec):
                _rel_block(path, name, old_prop, new_prop, code)
            else:
                _attr_block(stage, prim, path, name, layer, old_prop, new_prop, code)
        if len(code.items) > before_items and not code.items[before_items]["python"].startswith("prim = "):
            code.items[before_items]["python"] = f"prim = stage.GetPrimAtPath({path!r})\n" + \
                code.items[before_items]["python"]
    for path in sorted(old_prims):
        parent = path.rsplit("/", 1)[0] or "/"
        if path not in new_prims and (parent == "/" or parent in new_prims or parent not in old_prims):
            code.add(path, "prim removed from this layer", [f"stage.RemovePrim({path!r})"])
    note = ""
    if new_variants != old_variants:
        note = "Some changes are inside variant blocks: written with prim.GetVariantSet(...).GetVariantEditContext()."
    return {"items": code.items, "modules": code.modules, "variant_note": note}


def _same_prop(old_layer: Any, layer: Any, prop_path: str, old_spec: Any, new_spec: Any) -> bool:
    from pxr import Sdf

    path = Sdf.Path(prop_path)
    if _info(old_spec) != _info(new_spec):
        return False
    return [(t, old_layer.QueryTimeSample(path, t)) for t in old_layer.ListTimeSamplesForPath(path)] == \
        [(t, layer.QueryTimeSample(path, t)) for t in layer.ListTimeSamplesForPath(path)]


def _indent(text: str) -> str:
    return "\n".join("    " + line if line else line for line in text.splitlines())


def _hidden_value_notes(stage: Any, old_layer: Any, layer: Any, limit: int = 5) -> list[str]:
    """Values this layer now holds that the stage does NOT show, because a stronger layer also sets them (seen live
    2026-12-09: a move written into day04_layout.usda stayed invisible under Day04.usda). Running the generated code
    with the same pen gives the same invisible result, so say so."""
    from pxr import Sdf

    notes: list[str] = []
    paths: list[Any] = []
    layer.Traverse(Sdf.Path.absoluteRootPath, lambda p: paths.append(p) if p.IsPropertyPath() else None)
    for path in paths:
        spec = layer.GetPropertyAtPath(path)
        if not isinstance(spec, Sdf.AttributeSpec) or not spec.HasDefaultValue():
            continue
        old = old_layer.GetPropertyAtPath(path)
        if old is not None and old.HasDefaultValue() and old.default == spec.default:
            continue
        attr = stage.GetAttributeAtPath(path)
        if not attr:
            continue
        stack = attr.GetPropertyStack()
        winner = next((s for s in stack if s.HasDefaultValue() or getattr(s, "timeSamples", None)), None)
        if winner is None or winner.layer == layer:
            continue
        notes.append(f"{path} is written into {layer.GetDisplayName()} but does NOT show: "
                     f"{winner.layer.GetDisplayName()} is stronger and sets it too (Composer: 'Overridden in a "
                     "stronger layer'). The code does the same; to see it, write with the pen on the stronger layer.")
        if len(notes) >= limit:
            break
    return notes


def click_python(stage: Any) -> dict[str, Any]:
    """The USD Python that does what your clicks did since click_snapshot: one block per change (prim defined, value
    set, op added, material bound, reference added, ...) with a plain 'what', plus the whole script ready for
    Script Editor. Compare it with click_changes (the .usda lines). Read-only."""
    from pxr import Sdf

    from .click_watch import _SNAPSHOTS, _key, _layers, _name

    snap = _SNAPSHOTS.get(_key(stage))
    if snap is None:
        return {"ok": False, "error": "No snapshot for this stage yet: call click_snapshot first, then click."}
    edit_layer = stage.GetEditTarget().GetLayer()
    stack = {layer.identifier for layer in stage.GetLayerStack(includeSessionLayers=False)}
    blocks, per_layer, modules = [], [], {"Usd"}
    notes = []
    for layer in _layers(stage, snap["include_session"]):
        old_text = snap["texts"].get(layer.identifier)
        if old_text is None or layer == stage.GetSessionLayer():
            continue
        new_text = layer.ExportToString()
        if new_text == old_text:
            continue
        old_layer = Sdf.Layer.CreateAnonymous(".usda")
        old_layer.ImportFromString(old_text)
        result = layer_python(stage, old_layer, layer)
        if not result["items"]:
            continue
        modules |= result["modules"]
        if result["variant_note"]:
            notes.append(result["variant_note"])
        notes.extend(_hidden_value_notes(stage, old_layer, layer))
        body = "\n\n".join(f"# {item['what']} ({item['prim']})\n{item['python']}" for item in result["items"])
        if layer == edit_layer:
            blocks.append(f"# --- {_name(layer, stage)} (the edit target: Python writes here by default) ---\n" + body)
        elif layer.identifier in stack:
            modules.add("Sdf")
            blocks.append(f"# --- {_name(layer, stage)} (not the edit target: lend it the pen) ---\n"
                          f"layer = Sdf.Layer.Find({layer.identifier!r})\nwith Usd.EditContext(stage, layer):\n"
                          + _indent(body))
        else:
            blocks.append(f"# --- {_name(layer, stage)}: not in the layer stack, so Python cannot target it from "
                          "this stage; open that file as its own stage ---\n" +
                          "\n".join("# " + line for line in body.splitlines()))
        per_layer.append({"layer": _name(layer, stage), "changes": [{"prim": i["prim"], "what": i["what"],
                                                                      "python": i["python"]} for i in result["items"]]})
    if not blocks:
        return {"ok": True, "read_only": True, "changes": [], "code": "",
                "plain": "No change since the snapshot in the watched layers (click, then call again)."}
    header = (f"from pxr import {', '.join(sorted(modules))}\nimport omni.usd\n\n"
              "stage = omni.usd.get_context().get_stage()\n\n")
    return {"ok": True, "read_only": True, "changes": per_layer, "code": header + "\n\n".join(blocks) + "\n",
            "notes": notes,
            "plain": f"{sum(len(l['changes']) for l in per_layer)} change(s) written as Python. Try: undo your "
                     "clicks (Ctrl+Z), paste 'code' into Script Editor, Run: the same result should appear.",
            "check_tip": "usd_code_verify(code=...) checks every pxr name in it."}
