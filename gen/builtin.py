import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import api as model
import classes
import values

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "redot"
FOLDER = PACKAGE / "builtin"
MAX_SLOTS = 4096
KEYWORDS = {"match", "self", "priv", "test", "struct", "loop", "for", "move", "provide", "const", "region", "recur", "true", "false", "if", "else", "while", "fn", "pub", "let", "return"}
OWNERS = {"bool": "Bool", "int": "Int", "float": "Float"}
INTEGER_TYPES = {"int", "Vector2i", "Vector3i", "Vector4i"}
TEXT_TYPES = {"String", "StringName", "NodePath"}
OPERATOR_NAMES = {"module": "modulo"}
LOCALS = {"function", "args", "offsets", "ret", "base", "variants"}
CONSTRUCTORS = {
    "Rect2.4": "from_components",
    "Rect2i.4": "from_components",
    "Transform2D.2": "from_rotation_position",
    "Transform2D.3": "from_rotation_scale_skew_position",
    "Plane.2": "from_normal",
    "Plane.4": "from_normal_point",
    "Plane.5": "from_points",
    "Plane.6": "from_components",
    "Quaternion.3": "from_axis_angle",
    "Quaternion.4": "from_arc",
    "Basis.3": "from_axis_angle",
    "Transform3D.3": "from_axes",
    "Color.2": "from_color_alpha",
    "Color.3": "from_rgb",
    "Color.5": "from_code",
    "Color.6": "from_code_alpha",
    "Dictionary.2": "new_typed",
    "Array.2": "new_typed",
}


@dataclass
class Entry:
    key: str
    name: str
    receiver: str | None
    parameters: list[str]
    returned: str | None
    is_mutating: bool = False
    is_variadic: bool = False
    text: str = field(default="", repr=False)


@dataclass(frozen=True)
class Parameter:
    declaration: str
    bound: str | None
    setup: list[str]
    words: list[str]


def snake(name):
    name = re.sub(r"([a-z0-9])([A-Z][a-z])", r"\1_\2", name)
    return name.lower()


def safe(name):
    return f"r#{name}" if name in KEYWORDS else name


def is_generic(type_name):
    return type_name == "Variant" or type_name in TEXT_TYPES


def owner_of(name):
    return OWNERS.get(name) or values.blood_name(name)


def zeros(count):
    return f"[{', '.join(['0'] * count)}]"


class Generator:
    def __init__(self, api):
        self.api = api
        self.builtins = {b.name: b for b in api.builtins}
        self.constants = values.type_constants(api)
        self.classes = classes.Generator(api)
        self.slots = 0
        self.entries = {}

    def slot(self):
        self.slots += 1
        if self.slots > MAX_SLOTS:
            sys.exit(f"more than {MAX_SLOTS} function slots")
        return self.slots - 1

    def add(self, entry):
        if entry.key in self.entries or any(e.name == entry.name for e in self.entries.values()):
            sys.exit(f"{entry.key}: {entry.name} already exists")
        self.entries[entry.key] = entry
        return entry.text

    def count(self, name):
        if name == "Variant":
            return values.VARIANT_WORDS
        return 1 if name in (None, "Nil", "Object") else values.word_count(self.builtins[name])

    def pack(self, name, value):
        if name == "Nil":
            return "[0]"
        if name == "bool":
            return f"[if {value} {{ 1 }} else {{ 0 }}]"
        if name == "int":
            return f"[{value}.to_u64()]"
        if name == "float":
            return f"[{value}.to_bits()]"
        if name == "Object":
            return f"[{value}.pointer()]"
        return f"{values.words_function(values.blood_name(name))}({value})"

    def unpack(self, name, words):
        if name == "bool":
            return f"{words}[0] != 0"
        if name == "int":
            return f"{words}[0].to_i64()"
        if name == "float":
            return f"std.f64.from_bits({words}[0])"
        if name == "Object":
            return f"Object.from_pointer({words}[0])"
        return f"{values.read_function(values.blood_name(name))}({words})"

    def bind(self, local, name, value):
        return f"let {local}: [u64; {self.count(name)}] = {self.pack(name, value)}"

    def parameter(self, name, type_name, default, letter, as_variant=False):
        shown = safe(name)
        if type_name == "Variant" or as_variant or type_name in TEXT_TYPES:
            is_text = type_name in TEXT_TYPES and not as_variant
            hold = f"hold_text({self.constants[type_name]}, {shown})" if is_text else f"hold_variant({shown})"
            is_generic = is_text or type_name == "Variant"
            count = 1 if is_text else values.VARIANT_WORDS
            return Parameter(
                f"{shown}: {letter if is_generic else values.blood_name(type_name)}",
                f"{letter}: ?Discard + {'Text' if is_text else 'Argument'}" if is_generic else None,
                [f"let {name}_held = {hold}", f"defer drop_held(move {name}_held)"],
                [f"{name}_held.words[{i}]" for i in range(count)],
            )
        blood = values.blood_name(type_name)
        declaration = f"{shown}: {blood}" + (f" = {self.literal(type_name, default)}" if default is not None else "")
        if type_name in ("bool", "int", "float", "Object"):
            return Parameter(declaration, None, [], [self.pack(type_name, shown)[1:-1]])
        local = f"{name}_packed"
        words = [f"{local}[{i}]" for i in range(self.count(type_name))]
        return Parameter(declaration, None, [self.bind(local, type_name, shown)], words)

    def parameters(self, arguments, as_variant=False):
        clashes = LOCALS & {a.name for a in arguments}
        if clashes - {"base"}:
            sys.exit(f"parameters clash with generated locals: {clashes}")
        defaults = {}
        for argument in reversed(arguments):
            if argument.default is None or is_generic(argument.type):
                break
            defaults[argument.name] = argument.default
        return [
            self.parameter(a.name, a.type, defaults.get(a.name), chr(ord("A") + place), as_variant)
            for place, a in enumerate(arguments)
        ]

    def literal(self, type_name, text):
        if type_name in ("bool", "int"):
            return text
        if type_name == "float":
            return self.number("float", text)
        numbers = iter(text[text.index("(") + 1 : -1].split(", "))
        result = self.structure(type_name, numbers)
        if next(numbers, None) is not None:
            sys.exit(f"cannot read constant {text}")
        return result

    def structure(self, type_name, numbers):
        parts = []
        for name, member in values.fields(self.builtins[type_name]):
            if member.storage in values.STORAGE:
                kind = "float" if member.type == "float" else "int"
                parts.append(f"{name}: {self.number(kind, next(numbers))}")
            else:
                parts.append(f"{name}: {self.structure(member.storage, numbers)}")
        return f"{type_name} {{ {', '.join(parts)} }}"

    @staticmethod
    def number(kind, text):
        if kind == "int":
            return str(int(text))
        if text == "inf":
            return "std.f32.from_bits(0x7f800000)"
        plain = format(float(text), ".12f").rstrip("0")
        if float(plain) != float(text):
            sys.exit(f"cannot write {text} exactly")
        return plain + "0" if plain.endswith(".") else plain

    def finish(self, returned):
        return [self.unpack(returned, "ret")] if returned else []

    def zero_return(self, returned):
        count = self.count(returned)
        return f"let ret: [u64; {count}] = {zeros(count)}"

    def init_return(self, returned):
        lines = [self.zero_return(returned)]
        if returned in ("Array", "Dictionary"):
            lines.append(f"Builtin.default_value({self.constants[returned]}, mut ret)")
        return lines

    def arrange(self, parameters):
        words = [word for p in parameters for word in p.words]
        offsets, place = [], 0
        for p in parameters:
            offsets.append(place)
            place += len(p.words)
        return [
            f"let args: [u64; {max(len(words), 1)}] = [{', '.join(words) or '0'}]",
            f"let offsets: [u32; {len(offsets)}] = [{', '.join(map(str, offsets))}]",
        ]

    def function(self, key, name, receiver, parameters, returned, body, types, is_mutating=False, is_variadic=False):
        generics = ", ".join(p.bound for p in parameters if p.bound)
        generics = f"<{generics}>" if generics else ""
        shown = [receiver] if receiver else []
        declared = ", ".join(shown + [p.declaration for p in parameters])
        result = f" -> {values.blood_name(returned)}" if returned else ""
        lines = [line for p in parameters for line in p.setup] + body
        inner = "\n".join(f"    {line}" for line in lines)
        owner, _, short = name.rpartition(".")
        full = f"{owner}.{safe(short)}" if owner else safe(short)
        text = f"pub fn {full}{generics}({declared}){result} needs {{ Engine }} {{\n{inner}\n}}"
        entry = Entry(key, name, receiver, types, returned, is_mutating, is_variadic, text)
        return self.add(entry)

    def receiver_name(self, taken):
        return next(name for name in ("value", "target", "source") if name not in taken)

    def utility(self, slot, u):
        lookup = f'let function = Core.utility_function({slot}, "{u.name}", {u.hash})'
        key = f"u.{u.name}"
        types = [a.type for a in u.arguments]
        if u.is_vararg:
            call = "Builtin.utility_call_variadic(function, mut ret, variants)"
            return self.variadic(key, u.name, None, u, [], lookup, call)
        parameters = self.parameters(u.arguments)
        body = [*self.arrange(parameters), *self.init_return(u.return_type), lookup]
        body += ["Core.utility_call(function, mut ret, args, offsets)", *self.finish(u.return_type)]
        return [self.function(key, u.name, None, parameters, u.return_type, body, types)]

    def variadic(self, key, name, receiver, function, setup, lookup, call):
        parameters = self.parameters(function.arguments, as_variant=True)
        words = [word for p in parameters for word in p.words]
        types = [a.type for a in function.arguments]
        tail = [*self.init_return(function.return_type), lookup, call, *self.finish(function.return_type)]
        variants = f"let variants: [u64; {len(words)}] = [{', '.join(words)}]"
        plain = self.function(key, name, receiver, parameters, function.return_type, [*setup, variants, *tail], types)
        fixed = [a for a in function.arguments if a.type != "Variant"]
        leading = [Parameter(f"{safe(a.name)}: {values.blood_name(a.type)}", None, [], []) for a in fixed]
        leading.append(Parameter("values: [Arg]", None, [], []))
        if fixed:
            first = ", ".join(f"arg({safe(a.name)})" for a in fixed)
            gather = [f"let variants = variant_list([{first}])", "variants.append_move(variant_list(values))"]
        else:
            gather = ["let variants = variant_list(values)"]
        gather.append("defer drop_variants(move variants)")
        types = [a.type for a in fixed]
        rest = self.function(f"{key}.with", f"{name}_with", receiver, leading, function.return_type, [*setup, *gather, *tail], types, is_variadic=True)
        return [plain, rest]

    def method(self, b, m):
        key = f"m.{b.name}.{m.name}"
        name = f"{owner_of(b.name)}.{m.name}"
        value = self.receiver_name({a.name for a in m.arguments})
        is_mutating = not m.is_const and not m.is_static
        receiver, setup, base = None, [], "[0]"
        if not m.is_static:
            receiver = f"{'mut ' if is_mutating else ''}{value}: {values.blood_name(b.name)}"
            setup, base = [self.bind("base", b.name, value)], "base"
        call, mode = "method_call", ""
        if is_mutating:
            if not b.has_destructor:
                sys.exit(f"{key} changes a plain value")
            setup, base, call, mode = [], f"{value}.words", "method_call_mut", "mut "
        lookup = f'let function = Builtin.method({self.slot()}, {self.constants[b.name]}, "{m.name}", {m.hash})'
        if m.is_vararg:
            if is_mutating:
                sys.exit(f"{key} is variadic and changes its target")
            call = f"Builtin.method_call_variadic(function, {base}, mut ret, variants)"
            return self.variadic(key, name, receiver, m, setup, lookup, call)
        parameters = self.parameters(m.arguments)
        body = [*setup, *self.arrange(parameters), *self.init_return(m.return_type), lookup]
        body += [f"Builtin.{call}(function, {mode}{base}, mut ret, args, offsets)", *self.finish(m.return_type)]
        types = [a.type for a in m.arguments]
        full = self.function(key, name, receiver, parameters, m.return_type, body, types, is_mutating)
        return [full, *self.left_out(key, name, receiver, m, parameters, types, is_mutating)]

    def left_out(self, key, name, receiver, m, parameters, types, is_mutating):
        optional = [a for a in m.arguments if a.default is not None]
        if not any(is_generic(a.type) for a in optional):
            return []
        required = len(types) - len(optional)
        if not receiver or not is_generic(optional[0].type) or any(is_generic(a.type) for a in optional[1:]):
            sys.exit(f"{key} has defaults in an unexpected order")
        passed = [safe(a.name) for a in m.arguments[:required]]
        passed.append(self.generic_default(optional[0]))
        target = receiver.removeprefix("mut ").partition(":")[0]
        call = f"{target}.{safe(m.name)}({', '.join(passed)})"
        shown = [Parameter(p.declaration, p.bound, [], []) for p in parameters[:required]]
        return [self.function(f"{key}.default", f"{name}_default", receiver, shown, m.return_type, [call], types[:required], is_mutating)]

    @staticmethod
    def generic_default(argument):
        if argument.type == "Variant" and argument.default == "null":
            return "Nil {}"
        if argument.type == "String" and re.fullmatch(r'"[^"\\$]*"', argument.default):
            return argument.default
        sys.exit(f"cannot write default {argument.default} of {argument.name}")

    def constructor_name(self, b, c):
        given = CONSTRUCTORS.get(f"{b.name}.{c.index}")
        if given:
            return given
        if len(c.arguments) == 1 and c.arguments[0].name == "from":
            return f"from_{snake(c.arguments[0].type)}"
        if c.arguments:
            return "new"
        others = (self.constructor_name(b, o) for o in b.constructors if o.arguments)
        return "default" if "new" in others else "new"

    def constructor(self, b, c):
        key = f"c.{b.name}.{c.index}"
        name = f"{owner_of(b.name)}.{self.constructor_name(b, c)}"
        types = [a.type for a in c.arguments]
        parameters = self.parameters(c.arguments)
        lookup = f"let function = Builtin.constructor({self.slot()}, {self.constants[b.name]}, {c.index})"
        body = [*self.arrange(parameters), self.zero_return(b.name), lookup]
        body += ["Builtin.constructor_call(function, mut ret, args, offsets)"]
        body += ["Nil {}"] if b.name == "Nil" else self.finish(b.name)
        return self.function(key, name, None, parameters, b.name, body, types)

    @staticmethod
    def needs_checks(b, o):
        divides_integers = o.name in ("divide", "module") and {b.name, o.right_type} <= INTEGER_TYPES
        return o.right_type == "Variant" or divides_integers or (o.right_type == "Object" and o.name in ("in", "module"))

    def operator(self, b, o):
        right = o.right_type
        key = f"o.{b.name}.{o.name}" + (f".{right}" if right else "")
        name = OPERATOR_NAMES.get(o.name, o.name)
        if right and (right != b.name or o.name == "in"):
            name += f"_{snake(right)}"
        name = f"{owner_of(b.name)}.{name}"
        receiver = f"value: {values.blood_name(b.name)}"
        if self.needs_checks(b, o):
            parameter = self.parameter("right", right, None, "A")
            shown = Parameter(parameter.declaration, parameter.bound, [], [])
            body = [f"evaluate({o.code}, value, right).into<{values.blood_name(o.return_type)}>()"]
            return self.function(key, name, receiver, [shown], o.return_type, body, [right])
        body = [self.bind("base", b.name, "value")]
        parameters, second = [], "[0]"
        if right:
            parameters = [self.parameter("right", right, None, "A")]
            words = parameters[0].words
            body.append(f"let args: [u64; {len(words)}] = [{', '.join(words)}]")
            second = "args"
        types = f"{self.constants[b.name]}, {self.constants[right or 'Nil']}"
        body += [
            *self.init_return(o.return_type),
            f"let function = Builtin.operator({self.slot()}, {o.code}, {types})",
            f"Builtin.operator_call(function, base, {second}, mut ret)",
            *self.finish(o.return_type),
        ]
        return self.function(key, name, receiver, parameters, o.return_type, body, [right] if right else [])

    def write(self, key, name, b, lookup, call, extra, types, written):
        blood = values.blood_name(b.name)
        parameters = [*extra, self.parameter("to", written, None, "B")]
        words = parameters[-1].words
        body = [f"let args: [u64; {len(words)}] = [{', '.join(words)}]"]
        if b.has_destructor:
            body += [lookup, call.format(base="mut value.words")]
        else:
            store = f"value = {self.unpack(b.name, 'base')}"
            body += [self.bind("base", b.name, "value"), lookup, call.format(base="mut base"), store]
        return self.function(key, name, f"mut value: {blood}", parameters, None, body, [*types, written], is_mutating=True)

    def read(self, key, name, b, lookup, call, extra, types, returned):
        receiver = f"value: {values.blood_name(b.name)}"
        body = [self.bind("base", b.name, "value"), *self.init_return(returned), lookup, call, *self.finish(returned)]
        return self.function(key, name, receiver, extra, returned, body, types)

    def member(self, b, m):
        owner, kind = owner_of(b.name), self.constants[b.name]
        getter = f'let function = Builtin.getter({self.slot()}, {kind}, "{m.name}")'
        setter = f'let function = Builtin.setter({self.slot()}, {kind}, "{m.name}")'
        key = f"p.{b.name}.{m.name}"
        return [
            self.read(key, f"{owner}.{m.name}", b, getter, "Builtin.get(function, base, mut ret)", [], [], m.type),
            self.write(f"{key}.set", f"{owner}.set_{m.name}", b, setter, "Builtin.set(function, {base}, args)", [], [], m.type),
        ]

    def indexing(self, b):
        owner, kind = owner_of(b.name), self.constants[b.name]
        word, types = ("key", ["Variant"]) if b.is_keyed else ("index", ["int"])
        getter = f"let function = Builtin.{word}_getter({self.slot()}, {kind})"
        setter = f"let function = Builtin.{word}_setter({self.slot()}, {kind})"
        if b.is_keyed:
            place, given = self.parameter("key", "Variant", None, "A"), "key_held.words"
        else:
            place, given = Parameter("index: i64", None, [], []), "index"
        read = f"Builtin.get_{word}(function, base, {given}, mut ret)"
        write = f"Builtin.set_{word}(function, {{base}}, {given}, args)"
        return [
            self.read(f"i.{b.name}", f"{owner}.get_{word}", b, getter, read, [place], types, b.index_type),
            self.write(f"i.{b.name}.set", f"{owner}.set_{word}", b, setter, write, [place], types, b.index_type),
        ]

    def constant(self, b, c):
        blood = values.blood_name(c.type)
        entry = Entry(f"k.{b.name}.{c.name}", f"{owner_of(b.name)}.{c.name}", None, [], c.type)
        entry.text = f"pub const {entry.name}: {blood} = {self.literal(c.type, c.value)}"
        return self.add(entry)

    def enums(self, b):
        for enum in b.enums:
            for name in enum.values:
                self.add(Entry(f"v.{b.name}.{name}", f"{owner_of(b.name)}.{name}", None, [], "int"))
        return self.classes.enum_definitions(owner_of(b.name), b.enums, {})

    def builtin(self, b):
        parts = [f"pub struct {OWNERS[b.name]} {{}}"] if b.name in OWNERS else []
        if b.constants:
            parts.append("\n".join(self.constant(b, c) for c in b.constants))
        parts += self.enums(b)
        parts += [self.constructor(b, c) for c in b.constructors]
        for m in b.members:
            parts += self.member(b, m)
        if b.index_type:
            parts += self.indexing(b)
        for m in b.methods:
            parts += self.method(b, m)
        parts += [self.operator(b, o) for o in b.operators]
        return parts

    def files(self):
        utilities = [text for slot, u in enumerate(self.api.utilities) for text in self.utility(slot, u)]
        parts = {PACKAGE / "utility.blood": utilities}
        for b in self.api.builtins:
            parts[FOLDER / f"{snake(b.name)}.blood"] = self.builtin(b)
        return {path: "\n\n".join(["namespace redot", *text]) + "\n" for path, text in parts.items()}


def main():
    generator = Generator(model.load())
    files = generator.files()
    FOLDER.mkdir(exist_ok=True)
    for path, text in files.items():
        path.write_text(text, encoding="utf-8", newline="\n")
    for path in FOLDER.glob("*.blood"):
        if path not in files:
            path.unlink()
    size = sum(len(text) for text in files.values())
    print(f"redot/utility.blood and redot/builtin: {len(files)} files, {len(generator.entries)} definitions, {generator.slots} slots, {size:,} bytes")


if __name__ == "__main__":
    main()
