import re
import sys
from pathlib import Path

import api as model
import values

ROOT = Path(__file__).resolve().parent.parent
REDOT = ROOT / "redot"
PACKAGE = ROOT / "classes"
INHERITED = PACKAGE / "inherited.txt"

BASE = "RefCounted"
RENAMED_CLASSES = {"Engine": "EngineSingleton"}
RENAMED_METHODS = {("GDScript", "new"): "new_instance"}
RESERVED_METHODS = {"copy": "copy_"}
KEYWORDS = {
    "all", "as", "assert", "async", "await", "break", "buf", "bundle", "catch", "const", "continue", "default", "defer",
    "derive", "dyn", "else", "ensures", "enum", "errdefer", "export", "extern", "fail", "fails", "false", "fn", "for",
    "fork", "from", "if", "impl", "in", "is", "layer", "let", "linear", "loop", "match", "move", "mut", "namespace",
    "needs", "priv", "provide", "pub", "race", "recur", "region", "requires", "return", "scope", "self", "service",
    "spawn", "static", "struct", "test", "trait", "true", "try", "type", "use", "view", "where", "while", "with",
}
TEXT = {"String", "StringName", "NodePath"}
CONTAINERS = {"Array", "Dictionary"}
OWN_NAMES = {"free", "retain", "release", "cast", "singleton", "is_null", "object_address", "from_address", "class_slot", "class_name", "is_counted"}
OBJECT_NAMES = OWN_NAMES | {"pointer", "from_pointer", "from_instance_id"}
LOCALS = {"this", "given", "extra_args", "fixed_args", "engine_args", "engine_offsets", "engine_ret", "engine_a0", "engine_a1", "engine_a2", "engine_a3"}
FAST_VOID = {(): "call_0_void", (1,): "call_1_void", (1, 1): "call_2_void", (2,): "call_2w_void", (1, 1, 1): "call_3_void", (1, 2): "call_1_2w_void", (1, 1, 1, 1): "call_4_void"}
FAST_RET = {(): "call_0_ret", (1,): "call_1_ret", (1, 1): "call_2_ret", (2,): "call_2w_ret", (1, 1, 1): "call_3_ret"}
NULL_DEFAULT = "[0, 0, 0]"
VARIANT_DEFAULTS = {"null": NULL_DEFAULT, "0": "[2, 0, 0]"}
SLOT_NAMES = {
    "NOTIFICATION": ("Object", "notification"),
    "INIT_REF": ("RefCounted", "init_ref"),
    "REFERENCE": ("RefCounted", "reference"),
    "UNREFERENCE": ("RefCounted", "unreference"),
}


def snake(name):
    name = re.sub(r"([a-z0-9])([A-Z][a-z])", r"\1_\2", name)
    return re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name).lower()


def safe(name):
    return f"r#{name}" if name in KEYWORDS else name


def is_callable(method):
    return not method.is_virtual


def is_typable_virtual(method):
    return method.is_virtual and not any("*" in a.type for a in method.arguments) and not (method.return_type and "*" in method.return_type)


def numbers(text):
    return [n.strip() for n in text[text.index("(") + 1:-1].split(",")]


def decimal(text):
    return text if "." in text or "e" in text else text + ".0"


def quoted(text):
    return '"' + text.replace("$", "$$") + '"'


class Parameter:
    def __init__(self, shown, words, bound=None, setup=()):
        self.shown = shown
        self.words = words
        self.bound = bound
        self.setup = list(setup)


class Generator:
    def __init__(self, api):
        self.api = api
        self.classes = {c.name: c for c in api.classes}
        self.builtins = {b.name: b for b in api.builtins}
        self.codes = {b.name: values.type_codes(api)[constant] for b, constant in ((b, values.type_constants(api)[b.name]) for b in api.builtins)}
        self.codes |= {"Object": values.type_codes(api)["TYPE_OBJECT"], "Variant": values.type_codes(api)["TYPE_MAX"]}
        self.class_slots = {c.name: i for i, c in enumerate(api.classes)}
        self.method_slots = {}
        for c in api.classes:
            for m in filter(is_callable, c.methods):
                self.method_slots[c.name, m.name] = len(self.method_slots)
        self.enums = {f"{c.name}.{e.name}": (c.name, e) for c in api.classes for e in c.enums}
        self.enums |= {e.name: (None, e) for e in api.global_enums}
        self.argument_classes = sorted(
            {a.type for c in api.classes for m in filter(is_callable, c.methods) for a in m.arguments if a.type in self.classes} - {"Object"}
        )

    def name_of(self, class_name):
        return RENAMED_CLASSES.get(class_name, class_name)

    def method_name(self, class_name, method_name):
        return RENAMED_METHODS.get((class_name, method_name)) or RESERVED_METHODS.get(method_name, method_name)

    def chain(self, name):
        while name:
            yield name
            name = self.classes[name].inherits

    def is_counted(self, name):
        return self.classes[name].is_refcounted

    def enum_type(self, type_name):
        name = type_name.partition("::")[2]
        owner, enum = self.enums[name]
        prefix = f"{self.name_of(owner)}." if owner else ""
        return f"redot.{prefix}{enum.name}"

    def enum_value(self, type_name, value):
        owner, enum = self.enums[type_name.partition("::")[2]]
        for name, number in enum.values.items():
            if number == int(value):
                return f"redot.{self.constant_owner(owner, enum)}{name}"
        return f"{self.enum_type(type_name)} {{ value: {value} }}"

    def constant_owner(self, owner, enum):
        if owner:
            return f"{self.name_of(owner)}."
        return "Variant." if enum.name.startswith("Variant.") else ""

    def plain_type(self, type_name):
        prefix = type_name.partition("::")[0]
        if prefix == "typedarray":
            return "Array"
        if prefix == "typeddictionary":
            return "Dictionary"
        if prefix in ("enum", "bitfield") and type_name.partition("::")[2] not in self.enums:
            return "int"
        return type_name

    def blood_type(self, type_name):
        if type_name in ("bool", "int", "float"):
            return values.NATIVE[type_name]
        if type_name in self.classes:
            return f"redot.{self.name_of(type_name)}"
        return f"redot.{values.blood_name(type_name)}"

    def word_count(self, type_name):
        if type_name == "Variant":
            return values.VARIANT_WORDS
        builtin = self.builtins.get(type_name)
        return values.word_count(builtin) if builtin and type_name not in values.NATIVE else 1

    def struct_literal(self, type_name, leaves):
        parts = []
        for field, member in values.fields(self.builtins[type_name]):
            if member.storage in values.STORAGE:
                number = next(leaves)
                parts.append(f"{field}: {decimal(number) if member.storage == 'float' else number}")
            else:
                parts.append(f"{field}: {self.struct_literal(member.storage, leaves)}")
        return f"redot.{type_name} {{ {', '.join(parts)} }}"

    def default(self, type_name, text):
        if type_name in ("bool", "int"):
            return text
        if type_name == "float":
            return decimal(text)
        if type_name.startswith(("enum::", "bitfield::")):
            return self.enum_value(type_name, text)
        if type_name in TEXT:
            text = text.removeprefix("NodePath(").removesuffix(")").removeprefix("&")
            return quoted(text[1:-1])
        return self.struct_literal(type_name, iter(numbers(text)))

    def optional(self, name, type_name, words, setup):
        return Parameter(f"{name}: Option<view {self.blood_type(type_name)}> = .None", words, setup=setup)

    def parameter(self, argument, letter):
        shown, type_name = safe(argument.name), self.plain_type(argument.type)
        text = argument.default
        suffix = "" if text is None else None
        if type_name in self.classes:
            if text is not None:
                address = f"if {shown} is .Some(given) {{ given.object_address() }} else {{ 0 }}"
                local = f"{argument.name}_address"
                return self.optional(shown, type_name, [local], [f"let {local}: u64 = {address}"])
            marker = "" if type_name == "Object" else f" + redot.Is{self.name_of(type_name)}"
            return Parameter(f"{shown}: {letter}", [f"{shown}.object_address()"], f"{letter}: ?Discard + redot.Handle{marker}")
        if type_name.startswith(("enum::", "bitfield::")):
            suffix = "" if text is None else f" = {self.default(type_name, text)}"
            return Parameter(f"{shown}: {self.enum_type(type_name)}{suffix}", [f"{shown}.value.to_u64()"])
        if type_name in TEXT or type_name == "Variant" and text is None:
            is_text = type_name in TEXT
            held = f"{argument.name}_held"
            make = f"redot.Passed.text({self.codes[type_name]}, {shown})" if is_text else f"redot.Passed.variant({shown})"
            setup = [f"let {held} = {make}", f"defer redot.Passed.drop(move {held})"]
            words = [f"{held}.word({i})" for i in range(1 if is_text else values.VARIANT_WORDS)]
            if text is not None:
                return Parameter(f"{shown}: str = {self.default(type_name, text)}", words, setup=setup)
            trait = "Text" if is_text else "Argument"
            return Parameter(f"{shown}: {letter}", words, f"{letter}: ?Discard + redot.{trait}", setup)
        if type_name in ("bool", "int", "float"):
            suffix = "" if text is None else f" = {self.default(type_name, text)}"
            word = {"bool": f"if {shown} {{ 1 }} else {{ 0 }}", "int": f"{shown}.to_u64()", "float": f"{shown}.to_bits()"}[type_name]
            return Parameter(f"{shown}: {self.blood_type(type_name)}{suffix}", [word])
        count = self.word_count(type_name)
        local = f"{argument.name}_words"
        words = [f"{local}[{i}]" for i in range(count)]
        is_owning = type_name == "Variant" or self.builtins[type_name].has_destructor
        if text is not None and (is_owning or type_name == "RID"):
            return self.owning_default(argument, shown, type_name, count, words)
        suffix = "" if text is None else f" = {self.default(type_name, text)}"
        return Parameter(f"{shown}: {self.blood_type(type_name)}{suffix}", words, setup=[f"let {local} = {shown}.raw_words()"])

    def owning_default(self, argument, shown, type_name, count, words):
        local = f"{argument.name}_words"
        if type_name in CONTAINERS:
            if not re.fullmatch(r"\[\]|\{\}|Array\[\w+\]\(\[\]\)", argument.default):
                sys.exit(f"unknown default {argument.default}")
            held = f"{argument.name}_held"
            setup = [
                f"let {held} = redot.Passed.empty({self.codes[type_name]})",
                f"defer redot.Passed.drop(move {held})",
                f"let {local}: [u64; 1] = if {shown} is .Some(given) {{ given.raw_words() }} else {{ [{held}.word(0)] }}",
            ]
            return self.optional(shown, type_name, words, setup)
        if type_name == "Variant":
            empty = VARIANT_DEFAULTS[argument.default]
        elif argument.default == f"{type_name}()":
            empty = f"[{', '.join(['0'] * count)}]"
        else:
            sys.exit(f"unknown default {argument.default}")
        setup = [f"let {local}: [u64; {count}] = if {shown} is .Some(given) {{ given.raw_words() }} else {{ {empty} }}"]
        return self.optional(shown, type_name, words, setup)

    def result(self, type_name, words):
        type_name = self.plain_type(type_name)
        if type_name == "bool":
            return f"{words}[0] & 255 != 0"
        if type_name == "int":
            return f"{words}[0].to_i64()"
        if type_name == "float":
            return f"std.f64.from_bits({words}[0])"
        if type_name.startswith(("enum::", "bitfield::")):
            return f"{self.enum_type(type_name)} {{ value: {words}[0].to_i64() }}"
        if type_name == "Object":
            return f"redot.Object.from_pointer({words}[0])"
        if type_name in self.classes:
            return f"redot.{self.name_of(type_name)}.from_address({words}[0])"
        return f"{self.blood_type(type_name)}.from_raw_words({words})"

    def result_type(self, type_name):
        type_name = self.plain_type(type_name)
        return self.enum_type(type_name) if "::" in type_name else self.blood_type(type_name)

    def return_code(self, type_name):
        if type_name is None:
            return self.codes["Nil"]
        type_name = self.plain_type(type_name)
        if "::" in type_name:
            return self.codes["int"]
        return self.codes["Object"] if type_name in self.classes else self.codes[type_name]

    def field_path(self, name, target):
        steps = 0
        while name != target:
            name = self.classes[name].inherits
            steps += 1
        return ".parent" * steps

    def address(self, name):
        if name == "Object":
            return "this.pointer()"
        if self.is_counted(name):
            return f"this{self.field_path(name, BASE)}.pointer"
        return "this.pointer"

    def signature(self, owner, name, parameters, returned, is_static=False):
        bounds = ", ".join(p.bound for p in parameters if p.bound)
        shown = [] if is_static else [f"this: redot.{owner}"]
        shown += [p.shown for p in parameters]
        generic = f"<{bounds}>" if bounds else ""
        arrow = f" -> {returned}" if returned else ""
        return f"pub fn {owner}.{safe(name)}{generic}({', '.join(shown)}){arrow} needs {{ redot.Engine }}"

    def parameters(self, arguments):
        return [self.parameter(a, chr(ord("A") + i)) for i, a in enumerate(arguments)]

    def method(self, c, m):
        owner, name = self.name_of(c.name), self.method_name(c.name, m.name)
        slot = self.method_slots[c.name, m.name]
        lookup = f'{slot}, "{c.name}", "{m.name}", {m.hash}'
        if self.is_by_variant(m):
            return self.by_variant(c, m, owner, name, lookup)
        parameters = self.parameters(m.arguments)
        lines = [line for p in parameters for line in p.setup]
        words = [w for p in parameters for w in p.words]
        offsets, place = [], 0
        for p in parameters:
            offsets.append(str(place))
            place += len(p.words)
        count = self.word_count(self.plain_type(m.return_type)) if m.return_type else 1
        returned = self.result_type(m.return_type) if m.return_type else None
        shape = tuple(len(p.words) for p in parameters)
        plain_ret = self.plain_type(m.return_type) if m.return_type else None
        fast = None
        if not m.is_static:
            if m.return_type is None:
                fast = FAST_VOID.get(shape)
            elif plain_ret not in CONTAINERS:
                fast = FAST_RET.get(shape)
        if fast:
            addr = self.address(c.name)
            bound = []
            for i, w in enumerate(words):
                var = f"engine_a{i}"
                lines.append(f"let {var}: u64 = {w}")
                bound.append(var)
            if m.return_type:
                lines.append(f"let engine_ret: [u64; {count}] = [{', '.join(['0'] * count)}]")
            fast_args = ", ".join([str(slot), addr, *bound] + (["mut engine_ret"] if m.return_type else []))
            lines.append(f"if redot.Classes.{fast}({fast_args}) == 0 {{")
            lines.append(f"    let engine_args: [u64; {max(place, 1)}] = [{', '.join(bound) or '0'}]")
            lines.append(f"    let engine_offsets: [u32; {len(offsets)}] = [{', '.join(offsets)}]")
            if not m.return_type:
                lines.append("    let engine_ret: [u64; 1] = [0]")
            lines.append(f"    redot.Classes.call({lookup}, {addr}, engine_args, engine_offsets, {self.return_code(m.return_type)}, mut engine_ret)")
            lines.append("}")
            if m.return_type:
                lines.append(self.result(m.return_type, "engine_ret"))
            return self.function(self.signature(owner, name, parameters, returned, m.is_static), lines)
        lines.append(f"let engine_args: [u64; {max(place, 1)}] = [{', '.join(words) or '0'}]")
        lines.append(f"let engine_offsets: [u32; {len(offsets)}] = [{', '.join(offsets)}]")
        lines.append(f"let engine_ret: [u64; {count}] = [{', '.join(['0'] * count)}]")
        target = "" if m.is_static else f"{self.address(c.name)}, "
        call = "call_static" if m.is_static else "call"
        lines.append(f"redot.Classes.{call}({lookup}, {target}engine_args, engine_offsets, {self.return_code(m.return_type)}, mut engine_ret)")
        if m.return_type:
            lines.append(self.result(m.return_type, "engine_ret"))
        return self.function(self.signature(owner, name, parameters, returned, m.is_static), lines)

    def is_by_variant(self, m):
        return m.is_vararg or any(a.type.endswith("*") for a in m.arguments)

    def variant_parameters(self, m):
        parameters, passed = [], []
        for i, a in enumerate(m.arguments):
            letter, shown = chr(ord("A") + i), safe(a.name)
            if a.type.endswith("*"):
                parameters.append(Parameter(f"{shown}: u64", []))
                passed.append(f"redot.arg({shown}.to_i64())")
            elif a.type in self.classes:
                parameters.append(Parameter(f"{shown}: {letter}", [], f"{letter}: ?Discard + redot.Handle"))
                passed.append(f"redot.arg(redot.Object.from_pointer({shown}.object_address()))")
            else:
                parameters.append(Parameter(f"{shown}: {letter}", [], f"{letter}: ?Discard + redot.Argument"))
                passed.append(f"redot.arg({shown})")
        if m.is_vararg:
            parameters.append(Parameter("extra_args: [redot.Arg]", []))
        return parameters, passed

    def by_variant(self, c, m, owner, name, lookup):
        parameters, passed = self.variant_parameters(m)
        extra = "extra_args" if m.is_vararg else "[]"
        lines = [f"let fixed_args: Vec<redot.Arg> = [{', '.join(passed)}]"]
        call = f"redot.call_variadic({lookup}, {self.address(c.name)}, fixed_args, {extra})"
        returned = self.result_type(m.return_type) if m.return_type else None
        if m.return_type is None:
            call = f"{call}.release()"
        elif "::" in m.return_type:
            call = f"{returned} {{ value: {call}.into<i64>() }}"
        elif m.return_type != "Variant":
            call = f"{call}.into<{returned}>()"
        return self.function(self.signature(owner, name, parameters, returned), [*lines, call])

    def function(self, signature, lines):
        body = "\n".join(f"    {line}" for line in lines)
        return f"{signature} {{\n{body}\n}}"

    def forward(self, c, ancestor, name, arguments, m):
        parameters = self.variant_parameters(m)[0] if self.is_by_variant(m) else self.parameters(arguments)
        passed = [safe(a.name) for a in arguments] + (["extra_args"] if m.is_vararg else [])
        returned = self.result_type(m.return_type) if m.return_type else None
        call = f"this.as_{snake(ancestor)}().{safe(name)}({', '.join(passed)})"
        return self.function(self.signature(self.name_of(c.name), name, parameters, returned), [call])

    def find(self, name, method_name):
        for owner in self.chain(name):
            for m in self.classes[owner].methods:
                if m.name == method_name and is_callable(m):
                    return owner, m
        return None, None

    def accessors(self, c):
        for p in c.properties:
            if p.index is None:
                continue
            for prefix, method_name in (("get", p.getter), ("set", p.setter)):
                owner, m = self.find(c.name, method_name)
                if m:
                    yield f"{prefix}_{p.name}", owner, m, p.index

    def accessor(self, c, name, owner, m, index):
        arguments = m.arguments[1:]
        first = m.arguments[0].type
        number = self.enum_value(first, index) if "::" in first else str(index)
        target = "this" if owner == c.name else f"this.as_{snake(owner)}()"
        passed = ", ".join([number] + [safe(a.name) for a in arguments])
        returned = self.result_type(m.return_type) if m.return_type else None
        signature = self.signature(self.name_of(c.name), name, self.parameters(arguments), returned)
        return self.function(signature, [f"{target}.{safe(self.method_name(owner, m.name))}({passed})"])

    def inherited(self, c):
        for ancestor in list(self.chain(c.name))[1:]:
            parent = self.classes[ancestor]
            for m in parent.methods:
                if is_callable(m) and not m.is_static:
                    yield self.forward(c, ancestor, self.method_name(ancestor, m.name), m.arguments, m)
            for name, _, m, _ in self.accessors(parent):
                yield self.forward(c, ancestor, name, m.arguments[1:], m)

    def enum_definitions(self, owner, enums, constants):
        parts = []
        for enum in enums:
            prefix = f"{owner}." if owner else ""
            name = f"{prefix}{enum.name}"
            parts.append(f"@derive(Copy, Eq)\npub struct {name} {{ pub value: i64 }}")
            if enum.is_bitfield:
                parts.append(f"pub fn {name}.with(this: redot.{name}, other: redot.{name}) -> redot.{name} {{ redot.{name} {{ value: this.value | other.value }} }}")
                parts.append(f"pub fn {name}.has(this: redot.{name}, other: redot.{name}) -> bool {{ this.value & other.value == other.value }}")
            place = prefix or ("Variant." if enum.name.startswith("Variant.") else "")
            lines = [f"pub const {place}{key}: redot.{name} = redot.{name} {{ value: {number} }}" for key, number in enum.values.items()]
            parts.append("\n".join(lines))
        if constants:
            parts.append("\n".join(f"pub const {owner}.{name}: i64 = {number}" for name, number in constants.items()))
        return parts

    def construct(self, name, address):
        inner = f"redot.{self.name_of(BASE)} {{ pointer: {address} }}"
        for step in reversed(list(self.chain(name))[: list(self.chain(name)).index(BASE)]):
            inner = f"redot.{self.name_of(step)} {{ parent: {inner} }}"
        return inner

    def foundation(self, c):
        name, counted = self.name_of(c.name), self.is_counted(c.name)
        if c.name == BASE:
            struct = f"pub linear struct {name} {{ priv pointer: u64 }}"
        elif counted:
            struct = f"pub linear struct {name} {{ priv parent: redot.{self.name_of(c.inherits)} }}"
        else:
            struct = f"@derive(Copy, Eq)\npub struct {name} {{ priv pointer: u64 }}"
        made = self.construct(c.name, "address") if counted else f"redot.{name} {{ pointer: address }}"
        parts = [
            struct,
            f"impl redot.EngineObject for {name} {{\n"
            f"    fn class_slot() -> u32 {{ {self.class_slots[c.name]} }}\n"
            f'    fn class_name() -> str {{ "{c.name}" }}\n'
            f"    fn is_counted() -> bool {{ {'true' if counted else 'false'} }}\n"
            f"    fn from_address(address: u64) -> {name} {{ {made} }}\n}}",
            f"impl redot.Handle for {name} {{\n    fn object_address(this: {name}) -> u64 {{ {self.address(c.name)} }}\n}}",
        ]
        if c.name in self.argument_classes:
            parts.append(f"pub trait Is{name} {{}}")
            parts.append(f"impl Is{name} for redot.Null {{}}")
        markers = [f"impl Is{self.name_of(a)} for {name} {{}}" for a in self.chain(c.name) if a in self.argument_classes]
        if markers:
            parts.append("\n".join(markers))
        for ancestor in list(self.chain(c.name))[1:]:
            shown = f"redot.{self.name_of(ancestor)}"
            if ancestor == "Object":
                body, returned = f"redot.Object.from_pointer({self.address(c.name)})", shown
            elif counted:
                body, returned = f"this{self.field_path(c.name, ancestor)}", f"view {shown}"
            else:
                body, returned = f"{shown}.from_address(this.pointer)", shown
            parts.append(f"pub fn {name}.as_{snake(ancestor)}(this: redot.{name}) -> {returned} {{ {body} }}")
        parts.append(f"pub fn {name}.is_null(this: redot.{name}) -> bool {{ {self.address(c.name)} == 0 }}")
        parts.append(
            f"pub fn {name}.cast<T: ?Discard + redot.EngineObject>(this: redot.{name}) -> Option<T> needs {{ redot.Engine }} {{ this.as_object().cast<T>() }}"
        )
        if c.name in self.api.singletons:
            parts.append(self.function(
                f"pub fn {name}.singleton() -> redot.{name} needs {{ redot.Engine }}",
                [f'redot.{name}.from_address(redot.Classes.singleton({self.class_slots[c.name]}, "{c.name}"))'],
            ))
        elif c.is_instantiable:
            parts.append(self.function(
                f"pub fn {name}.new() -> redot.{name} needs {{ redot.Engine }}",
                [f'redot.{name}.from_address(redot.Classes.create_slot({self.class_slots[c.name]}, "{c.name}"))'],
            ))
        if counted:
            parts.append(self.function(
                f"pub fn {name}.retain(this: redot.{name}) -> redot.{name} needs {{ redot.Engine }}",
                [f"redot.Classes.retain({self.address(c.name)})", f"redot.{name}.from_address({self.address(c.name)})"],
            ))
            open_up = "let RefCounted { pointer } = move this" if c.name == BASE else f"let {name} {{ parent }} = move this"
            finish = "redot.Classes.release(pointer)" if c.name == BASE else "parent.release()"
            parts.append(self.function(f"pub fn {name}.release(move this: redot.{name}) needs {{ redot.Engine }}", [open_up, finish]))
        elif c.name not in self.api.singletons:
            parts.append(self.function(f"pub fn {name}.free(this: redot.{name}) needs {{ redot.Engine }}", ["this.as_object().free()"]))
        return parts

    def virtual(self, c, m):
        owner = self.name_of(c.name)
        name = "on_" + m.name.lstrip("_")
        param_types = ["mut T"]
        setup = []
        passed = ["mut instance"]
        for i, a in enumerate(m.arguments):
            pt = self.plain_type(a.type)
            bt = self.result_type(a.type)
            param_types.append(bt)
            if pt in self.classes:
                if self.is_counted(pt):
                    setup.append(f"let arg{i} = call.read_ref<{bt}>({i})")
                    setup.append(f"defer arg{i}.release()")
                    passed.append(f"arg{i}")
                elif pt == "Object":
                    passed.append(f"call.read<redot.Object>({i})")
                else:
                    passed.append(f"call.read_object<{bt}>({i})")
            elif pt.startswith(("enum::", "bitfield::")):
                passed.append(f"{bt} {{ value: call.read<i64>({i}) }}")
            elif pt == "Variant" or (pt in self.builtins and self.builtins[pt].has_destructor):
                setup.append(f"let arg{i} = call.read<{bt}>({i})")
                setup.append(f"defer redot.VirtualCall.drop(move arg{i})")
                passed.append(f"arg{i}")
            else:
                passed.append(f"call.read<{bt}>({i})")
        call_expr = f"body({', '.join(passed)})"
        if m.return_type is None:
            ret_bt = "()"
            return_kind = 40
            return_is_ref = 0
            tail = [call_expr]
        else:
            rt = self.plain_type(m.return_type)
            ret_bt = self.result_type(m.return_type)
            return_kind = self.return_code(m.return_type)
            return_is_ref = 1 if (rt in self.classes and self.is_counted(rt)) else 0
            if return_is_ref:
                tail = [f"let result = {call_expr}", "call.write_ref(result)", "result.release()"]
            elif rt in self.classes and rt != "Object":
                tail = [f"call.write_object({call_expr})"]
            elif rt.startswith(("enum::", "bitfield::")):
                tail = [f"call.write({call_expr}.value)"]
            else:
                tail = [f"call.write({call_expr})"]
        header = f"pub fn {owner}.{name}<T: std.Storable>(mut class: redot.Class<T>, body: ({', '.join(param_types)}) -> {ret_bt}) needs {{ redot.Engine }}"
        call_arg = "_" if not m.arguments and m.return_type is None else "call"
        inner = setup + tail
        bind = f'class.bind_virtual("{m.name}", {m.hash}, {return_kind}, {return_is_ref})'
        if len(inner) == 1:
            return self.function(header, [f"{bind} {{ instance, {call_arg} => {inner[0]} }}"])
        lines = [f"{bind} {{ instance, {call_arg} =>"] + [f"    {line}" for line in inner] + ["}"]
        return self.function(header, lines)

    def check_names(self, c):
        names = (
            [self.method_name(c.name, m.name) for m in filter(is_callable, c.methods)]
            + [a[0] for a in self.accessors(c)]
            + ["on_" + m.name.lstrip("_") for m in filter(is_typable_virtual, c.methods)]
        )
        reserved = OBJECT_NAMES if c.name == "Object" else OWN_NAMES | {"new"} | {f"as_{snake(a)}" for a in self.chain(c.name)}
        clashes = reserved & set(names)
        if clashes or len(names) != len(set(names)):
            sys.exit(f"{c.name}: names clash {clashes or sorted(n for n in names if names.count(n) > 1)}")
        locals_used = {a.name for m in c.methods for a in m.arguments if a.name in LOCALS}
        if locals_used:
            sys.exit(f"{c.name}: arguments clash with locals {locals_used}")

    def members(self, c):
        self.check_names(c)
        parts = self.enum_definitions(self.name_of(c.name), c.enums, c.constants)
        parts += [self.method(c, m) for m in filter(is_callable, c.methods)]
        parts += [self.accessor(c, *a) for a in self.accessors(c)]
        parts += [self.virtual(c, m) for m in filter(is_typable_virtual, c.methods)]
        return parts

    def class_file(self, c, with_inherited):
        parts = ["namespace redot"] + self.foundation(c) + self.members(c)
        if with_inherited:
            parts += self.inherited(c)
        return "\n\n".join(parts) + "\n"

    def object_file(self):
        new = self.function("pub fn Object.new() -> redot.Object needs { redot.Engine }", ['redot.Object.from_pointer(redot.Classes.create("Object"))'])
        return "\n\n".join(["namespace redot", new] + self.members(self.classes["Object"])) + "\n"

    def enums_file(self):
        return "\n\n".join(["namespace redot"] + self.enum_definitions("", self.api.global_enums, {})) + "\n"

    def raw_file(self):
        parts = ["namespace redot"]
        for name in [b.name for b in self.api.builtins if b.name not in values.NATIVE] + ["Variant"]:
            blood, count = values.blood_name(name), self.word_count(name)
            parts.append(f"pub fn {blood}.raw_words(value: {blood}) -> [u64; {count}] {{ {values.words_function(blood)}(value) }}")
            parts.append(f"pub fn {blood}.from_raw_words(words: [u64; {count}]) -> {blood} {{ {values.read_function(blood)}(words) }}")
        return "\n\n".join(parts) + "\n"

    def slots_file(self):
        hashes = {m.name: m.hash for name in ("Object", BASE) for m in self.classes[name].methods}
        lines = [f"\tMETHOD_SLOTS = {len(self.method_slots)},", f"\tCLASS_SLOTS = {len(self.class_slots)},", f"\tUTILITY_SLOTS = {len(self.api.utilities)},", f"\tSLOT_REF_COUNTED = {self.class_slots[BASE]},"]
        lines += [f"\tSLOT_{name} = {self.method_slots[key]}," for name, key in SLOT_NAMES.items()]
        constants = [f"static const int64_t HASH_{name} = {hashes[key[1]]};" for name, key in SLOT_NAMES.items()]
        return "\n".join(["#pragma once", "", "enum {", *lines, "};", "", *constants, ""])


def read_inherited(generator):
    names = INHERITED.read_text(encoding="utf-8").split()
    if names == ["*"]:
        return set(generator.classes)
    unknown = [n for n in names if n not in generator.classes]
    if unknown:
        sys.exit(f"{INHERITED}: Redot has no class {', '.join(unknown)}")
    return set(names)


def write(path, text):
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8", newline="\n")
    return len(text.encode())


def main():
    generator = Generator(model.load())
    size = write(REDOT / "glue" / "class_slots.h", generator.slots_file())
    size += write(REDOT / "raw.blood", generator.raw_file())
    size += write(REDOT / "enums.blood", generator.enums_file())
    size += write(REDOT / "object_methods.blood", generator.object_file())
    print(f"redot/: {size:,} bytes for Object, the global enums and raw words")
    listed = read_inherited(generator)
    files = {f"{snake(c.name)}.blood": generator.class_file(c, c.name in listed) for c in generator.api.classes if c.name != "Object"}
    for path in PACKAGE.glob("*.blood"):
        if path.name != "package.blood" and path.name not in files:
            path.unlink()
    size = sum(write(PACKAGE / name, text) for name, text in files.items())
    functions = sum(text.count("\npub fn ") for text in files.values())
    print(f"classes/: {len(files):,} classes, {len(generator.method_slots):,} engine methods, {functions:,} functions, {size:,} bytes, inherited methods for {len(listed):,} classes")


if __name__ == "__main__":
    main()
