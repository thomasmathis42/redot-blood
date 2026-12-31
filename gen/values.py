import sys
from pathlib import Path

import api as model

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "redot" / "types.blood"

NATIVE = {"Nil": "Nil", "bool": "bool", "int": "i64", "float": "f64"}
RENAMED = {"String": "GString"}
STORAGE = {"float": "f32", "int32": "i32"}
UNPACK = {"f32": "std.f32.from_bits({bits})", "i32": "{bits}.to_i32()"}
PACK = {"f32": "{value}.to_bits().to_u64()", "i32": "{value}.to_u32().to_u64()"}
FIELD_NAMES = {"Basis": {"x": "row_x", "y": "row_y", "z": "row_z"}}
OWN_METHODS = {"retain", "release"}
VALUE_WORDS = 8
VARIANT_WORDS = 3


def blood_name(name):
    return NATIVE.get(name) or RENAMED.get(name, name)


def fields(builtin):
    stored = [m for m in builtin.members if m.offset is not None]
    names = FIELD_NAMES.get(builtin.name, {})
    return [(names.get(m.name, m.name), m) for m in sorted(stored, key=lambda m: m.offset)]


def leaves(builtins, name, path, offset):
    for field, member in fields(builtins[name]):
        place = offset + member.offset
        if member.storage in STORAGE:
            yield f"{path}.{field}", STORAGE[member.storage], place
        else:
            yield from leaves(builtins, member.storage, f"{path}.{field}", place)


def place_of(offset):
    return offset // 8, offset % 8 * 8


def read_leaf(kind, offset):
    word, shift = place_of(offset)
    bits = f"(words[{word}] >> {shift}).to_u32()" if shift else f"words[{word}].to_u32()"
    return UNPACK[kind].format(bits=bits)


def literal(builtins, name, offset, indent):
    lines = []
    for field, member in fields(builtins[name]):
        place = offset + member.offset
        if member.storage in STORAGE:
            value = read_leaf(STORAGE[member.storage], place)
        else:
            value = literal(builtins, member.storage, place, indent + "    ")
        lines.append(f"{indent}    {field}: {value}")
    return "\n".join([f"{name} {{", *lines, f"{indent}}}"])


def packed_words(builtin, builtins):
    words = [[] for _ in range(VALUE_WORDS)]
    for path, kind, offset in leaves(builtins, builtin.name, "value", 0):
        word, shift = place_of(offset)
        value = PACK[kind].format(value=path)
        words[word].append(f"({value} << {shift})" if shift else value)
    return [" | ".join(parts) for parts in words if parts]


def word_list(count):
    return ", ".join(f"words[{i}]" for i in range(count))


def padded(count):
    return ", ".join([f"words[{i}]" for i in range(count)] + ["0"] * (VALUE_WORDS - count))


def convert(name, constant, count, unpack, pack):
    return f"""impl Convert for {name} {{
    fn kind() -> u32 {{ {constant} }}
    fn from_value(move value: Value) -> {name} {{
        let words = value_words(value)
        {unpack}
    }}
    fn into_value(move value: {name}) -> Value {{
{pack}
    }}
}}

impl Argument for {name} {{
    fn argument_kind() -> u32 {{ {constant} }}
    fn argument_value(value: {name}) -> Value {{
        let words = {words_function(name)}(value)
        .Words([{padded(count)}])
    }}
}}"""


def packers(name, count, unpack, pack):
    return f"""priv fn {words_function(name)}(value: {name}) -> [u64; {count}] {{
{pack}
}}

priv fn {read_function(name)}(words: [u64; {count}]) -> {name} {{
    {unpack}
}}"""


def words_function(name):
    return f"{name.lower()}_words"


def read_function(name):
    return f"{name.lower()}_from_words"


def word_count(builtin):
    return (builtin.size + 7) // 8


def check_layout(builtin, builtins):
    covered = sorted(offset for _, _, offset in leaves(builtins, builtin.name, "value", 0))
    if covered != list(range(0, builtin.size, 4)):
        sys.exit(f"{builtin.name}: fields at {covered} do not fill {builtin.size} bytes")


def plain(builtin, constant, builtins):
    check_layout(builtin, builtins)
    lines = [f"    pub {field}: {STORAGE.get(m.storage, m.storage)}" for field, m in fields(builtin)]
    struct = "\n".join(["@repr(C)", "@derive(Copy, Eq)", f"pub struct {builtin.name} {{", *lines, "}"])
    count = word_count(builtin)
    words = ",\n".join(f"        {word}" for word in packed_words(builtin, builtins))
    helpers = packers(builtin.name, count, literal(builtins, builtin.name, 0, "    "), f"    [\n{words}\n    ]")
    pack = f"        let words = {words_function(builtin.name)}(value)\n        .Words([{padded(count)}])"
    unpack = f"{read_function(builtin.name)}([{word_list(count)}])"
    return f"{struct}\n\n{helpers}\n\n{convert(builtin.name, constant, count, unpack, pack)}"


def identifier(builtin, constant):
    struct = f"@repr(C)\n@derive(Copy, Eq)\npub struct {builtin.name} {{ priv id: u64 }}"
    unpack = f"{builtin.name} {{ id: words[0] }}"
    helpers = packers(builtin.name, 1, unpack, "    [value.id]")
    pack = "        .Words([value.id, 0, 0, 0, 0, 0, 0, 0])"
    return f"{struct}\n\n{helpers}\n\n{convert(builtin.name, constant, 1, unpack, pack)}"


def owning(name, constant, count):
    unpack = f"{name} {{ words: [{word_list(count)}] }}"
    pack = f"        let {name} {{ words }} = move value\n        .Words([{padded(count)}])"
    zeros = ", ".join(["0"] * count)
    helpers = packers(name, count, f"{name} {{ words }}", f"    [{', '.join(f'value.words[{i}]' for i in range(count))}]")
    return f"""pub linear struct {name} {{ priv words: [u64; {count}] }}

pub fn {name}.retain(value: {name}) -> {name} needs {{ Engine }} {{
    let words: [u64; {count}] = [{zeros}]
    Core.copy({constant}, mut words, value.words)
    {name} {{ words }}
}}

pub fn {name}.release(move value: {name}) needs {{ Engine }} {{
    let {name} {{ words }} = move value
    Core.destroy({constant}, mut words)
}}

{helpers}

{convert(name, constant, count, unpack, pack)}"""


def check_copy_constructor(builtin):
    copy = [c for c in builtin.constructors if c.index == 1]
    if not copy or [a.type for a in copy[0].arguments] != [builtin.name]:
        sys.exit(f"{builtin.name}: constructor 1 does not copy")


def definition(builtin, constant, builtins):
    clashes = OWN_METHODS & {m.name for m in builtin.methods}
    if clashes:
        sys.exit(f"{builtin.name}: Redot also has {clashes}")
    if builtin.name != "Nil":
        check_copy_constructor(builtin)
    if builtin.name in NATIVE:
        return None
    if builtin.has_destructor:
        return owning(blood_name(builtin.name), constant, builtin.size // 8)
    if builtin.members:
        return plain(builtin, constant, builtins)
    return identifier(builtin, constant)


def type_codes(api):
    return next(e.values for e in api.global_enums if e.name == "Variant.Type")


def type_constants(api):
    names = {name.replace("_", ""): name for name in type_codes(api)}
    constants = {b.name: names["TYPE" + b.name.upper()] for b in api.builtins}
    return constants | {"Object": "TYPE_OBJECT", "Variant": "TYPE_VARIANT"}


def generate(api):
    builtins = {b.name: b for b in api.builtins}
    codes = type_codes(api)
    constants = type_constants(api)
    values = [f"const {constants[b.name]}: u32 = {codes[constants[b.name]]}" for b in api.builtins]
    values.append(f"const TYPE_OBJECT: u32 = {codes['TYPE_OBJECT']}")
    values.append(f"const TYPE_VARIANT: u32 = {codes['TYPE_MAX']}")
    definitions = [definition(b, constants[b.name], builtins) for b in api.builtins]
    parts = ["namespace redot", "\n".join(values), *filter(None, definitions)]
    parts.append(owning("Variant", "TYPE_VARIANT", VARIANT_WORDS))
    return "\n\n".join(parts) + "\n"


def main():
    text = generate(model.load())
    OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"redot/{OUTPUT.name}: {len(text):,} bytes")


if __name__ == "__main__":
    main()
