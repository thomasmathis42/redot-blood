import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

DUMP = Path(__file__).resolve().parent.parent / "api" / "extension_api.json"
BUILD = "float_64"

EXPECTED_COUNTS = {
    "utility functions": 125,
    "builtin types": 38,
    "builtin methods": 1007,
    "builtin constructors": 156,
    "builtin operators": 749,
    "builtin members": 62,
    "builtin constants": 210,
    "engine classes": 993,
    "engine methods": 16089,
    "engine properties": 4007,
    "engine signals": 486,
    "singletons": 39,
    "global enums": 22,
}


@dataclass(frozen=True)
class Argument:
    name: str
    type: str
    meta: str | None
    default: str | None


@dataclass(frozen=True)
class Function:
    name: str
    hash: int
    arguments: list[Argument]
    return_type: str | None
    return_meta: str | None
    is_vararg: bool
    is_const: bool
    is_static: bool
    is_virtual: bool
    description: str = ""


@dataclass(frozen=True)
class Constructor:
    index: int
    arguments: list[Argument]
    description: str = ""


@dataclass(frozen=True)
class Operator:
    symbol: str
    name: str
    code: int
    right_type: str | None
    return_type: str
    description: str = ""


@dataclass(frozen=True)
class Member:
    name: str
    type: str
    offset: int | None
    storage: str | None
    description: str = ""


@dataclass(frozen=True)
class Constant:
    name: str
    type: str
    value: str
    description: str = ""


@dataclass(frozen=True)
class Enum:
    name: str
    is_bitfield: bool
    values: dict[str, int]
    value_descriptions: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Builtin:
    name: str
    size: int
    has_destructor: bool
    is_keyed: bool
    index_type: str | None
    methods: list[Function]
    constructors: list[Constructor]
    operators: list[Operator]
    members: list[Member]
    constants: list[Constant]
    enums: list[Enum]
    brief_description: str = ""
    description: str = ""


@dataclass(frozen=True)
class Property:
    name: str
    type: str
    getter: str | None
    setter: str | None
    index: int | None
    description: str = ""


@dataclass(frozen=True)
class Signal:
    name: str
    arguments: list[Argument]
    description: str = ""


@dataclass(frozen=True)
class EngineClass:
    name: str
    inherits: str | None
    api_type: str
    is_instantiable: bool
    is_refcounted: bool
    methods: list[Function]
    properties: list[Property]
    signals: list[Signal]
    enums: list[Enum]
    constants: dict[str, int]
    brief_description: str = ""
    description: str = ""
    constant_descriptions: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Api:
    version: str
    utilities: list[Function]
    builtins: list[Builtin]
    classes: list[EngineClass]
    singletons: dict[str, str]
    global_enums: list[Enum]
    global_constants: dict[str, int]
    native_structures: dict[str, str]
    sizes: dict[str, int] = field(repr=False)
    global_constant_descriptions: dict[str, str] = field(default_factory=dict)


SYMBOL_TO_ENUM = {
    "==": "EQUAL",
    "!=": "NOT_EQUAL",
    "<": "LESS",
    "<=": "LESS_EQUAL",
    ">": "GREATER",
    ">=": "GREATER_EQUAL",
    "+": "ADD",
    "-": "SUBTRACT",
    "*": "MULTIPLY",
    "/": "DIVIDE",
    "unary-": "NEGATE",
    "unary+": "POSITIVE",
    "%": "MODULE",
    "**": "POWER",
    "<<": "SHIFT_LEFT",
    ">>": "SHIFT_RIGHT",
    "&": "BIT_AND",
    "|": "BIT_OR",
    "^": "BIT_XOR",
    "~": "BIT_NEGATE",
    "and": "AND",
    "or": "OR",
    "xor": "XOR",
    "not": "NOT",
    "in": "IN",
}


def read_arguments(raw):
    return [
        Argument(a["name"], a["type"], a.get("meta"), a.get("default_value"))
        for a in raw.get("arguments", [])
    ]


def read_function(raw):
    returned = raw.get("return_value", {})
    return Function(
        name=raw["name"],
        hash=raw["hash"],
        arguments=read_arguments(raw),
        return_type=raw.get("return_type", returned.get("type")),
        return_meta=returned.get("meta"),
        is_vararg=raw["is_vararg"],
        is_const=raw.get("is_const", False),
        is_static=raw.get("is_static", False),
        is_virtual=raw.get("is_virtual", False),
        description=raw.get("description", ""),
    )


def read_enum(raw):
    values = {v["name"]: v["value"] for v in raw["values"]}
    descriptions = {v["name"]: v.get("description", "") for v in raw["values"]}
    return Enum(raw["name"], raw.get("is_bitfield", False), values, descriptions)


def read_builtin(raw, sizes, offsets, operator_codes):
    layout = offsets.get(raw["name"], {})
    operators = []
    for o in raw["operators"]:
        enum_name = SYMBOL_TO_ENUM[o["name"]]
        operators.append(
            Operator(
                symbol=o["name"],
                name=enum_name.lower(),
                code=operator_codes["OP_" + enum_name],
                right_type=o.get("right_type"),
                return_type=o["return_type"],
                description=o.get("description", ""),
            )
        )
    members = []
    for m in raw.get("members", []):
        place = layout.get(m["name"], {})
        members.append(
            Member(
                m["name"],
                m["type"],
                place.get("offset"),
                place.get("meta"),
                m.get("description", ""),
            )
        )
    return Builtin(
        name=raw["name"],
        size=sizes[raw["name"]],
        has_destructor=raw["has_destructor"],
        is_keyed=raw["is_keyed"],
        index_type=raw.get("indexing_return_type"),
        methods=[read_function(m) for m in raw.get("methods", [])],
        constructors=[
            Constructor(c["index"], read_arguments(c), c.get("description", ""))
            for c in raw["constructors"]
        ],
        operators=operators,
        members=members,
        constants=[
            Constant(c["name"], c["type"], c["value"], c.get("description", ""))
            for c in raw.get("constants", [])
        ],
        enums=[read_enum(e) for e in raw.get("enums", [])],
        brief_description=raw.get("brief_description", ""),
        description=raw.get("description", ""),
    )


def read_class(raw):
    return EngineClass(
        name=raw["name"],
        inherits=raw.get("inherits"),
        api_type=raw["api_type"],
        is_instantiable=raw["is_instantiable"],
        is_refcounted=raw["is_refcounted"],
        methods=[read_function(m) for m in raw.get("methods", [])],
        properties=[
            Property(
                p["name"],
                p["type"],
                p.get("getter"),
                p.get("setter"),
                p.get("index"),
                p.get("description", ""),
            )
            for p in raw.get("properties", [])
        ],
        signals=[
            Signal(s["name"], read_arguments(s), s.get("description", ""))
            for s in raw.get("signals", [])
        ],
        enums=[read_enum(e) for e in raw.get("enums", [])],
        constants={c["name"]: c["value"] for c in raw.get("constants", [])},
        brief_description=raw.get("brief_description", ""),
        description=raw.get("description", ""),
        constant_descriptions={c["name"]: c.get("description", "") for c in raw.get("constants", [])},
    )


def for_build(entries):
    return next(e for e in entries if e["build_configuration"] == BUILD)


def load(path=DUMP):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    sizes = {s["name"]: s["size"] for s in for_build(raw["builtin_class_sizes"])["sizes"]}
    offsets = {
        c["name"]: {m["member"]: m for m in c["members"]}
        for c in for_build(raw["builtin_class_member_offsets"])["classes"]
    }
    global_enums = [read_enum(e) for e in raw["global_enums"]]
    operator_codes = next(e.values for e in global_enums if e.name == "Variant.Operator")
    return Api(
        version=raw["header"]["version_full_name"],
        utilities=[read_function(u) for u in raw["utility_functions"]],
        builtins=[read_builtin(b, sizes, offsets, operator_codes) for b in raw["builtin_classes"]],
        classes=[read_class(c) for c in raw["classes"]],
        singletons={s["name"]: s["type"] for s in raw["singletons"]},
        global_enums=global_enums,
        global_constants={c["name"]: c["value"] for c in raw["global_constants"]},
        native_structures={n["name"]: n["format"] for n in raw["native_structures"]},
        sizes=sizes,
        global_constant_descriptions={c["name"]: c.get("description", "") for c in raw["global_constants"]},
    )


def counts(api):
    return {
        "utility functions": len(api.utilities),
        "builtin types": len(api.builtins),
        "builtin methods": sum(len(b.methods) for b in api.builtins),
        "builtin constructors": sum(len(b.constructors) for b in api.builtins),
        "builtin operators": sum(len(b.operators) for b in api.builtins),
        "builtin members": sum(len(b.members) for b in api.builtins),
        "builtin constants": sum(len(b.constants) for b in api.builtins),
        "engine classes": len(api.classes),
        "engine methods": sum(len(c.methods) for c in api.classes),
        "engine properties": sum(len(c.properties) for c in api.classes),
        "engine signals": sum(len(c.signals) for c in api.classes),
        "singletons": len(api.singletons),
        "global enums": len(api.global_enums),
    }


def main():
    actual = counts(load())
    wrong = []
    for group, count in actual.items():
        print(f"{group}: {count}")
        if count != EXPECTED_COUNTS[group]:
            wrong.append(f"{group}: expected {EXPECTED_COUNTS[group]}, got {count}")
    if wrong:
        sys.exit("\n".join(wrong))


if __name__ == "__main__":
    main()
