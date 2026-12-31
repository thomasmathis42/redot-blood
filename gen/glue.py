import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADER = ROOT / "api" / "gdextension_interface.h"
PACKAGE = ROOT / "redot"
EXPECTED_FUNCTIONS = 174

SCALARS = {
    "size_t": "u64",
    "int32_t": "i32",
    "int64_t": "i64",
    "uint64_t": "u64",
    "char32_t": "u32",
    "GDExtensionInt": "i64",
    "GDExtensionBool": "u8",
    "GDObjectInstanceID": "u64",
    "GDExtensionVariantType": "u32",
    "GDExtensionVariantOperator": "u32",
}
BUFFERS = {
    "char": "u8",
    "uint8_t": "u8",
    "char16_t": "u16",
    "char32_t": "u32",
    "wchar_t": "i32",
    "GDExtensionBool": "u8",
    "GDExtensionCallError": "i32",
    "GDExtensionGodotVersion": "u64",
    "GDExtensionGodotVersion2": "u64",
    "GDExtensionConstTypePtr": "u64",
    "GDExtensionConstVariantPtr": "u64",
}
LENGTHS = {"p_size", "p_length", "p_char_count", "p_max_write_length"}
VALUE_POINTER = re.compile(r"GDExtension(Const|Uninitialized)?(Variant|StringName|String|Type)Ptr")
FUNCTION = re.compile(r"@name ([a-z]\w*)\n.*?\ntypedef ([^;\n]*?)\(\*(\w+)\)\(([^;\n]*)\);", re.S)
PARAMETER = re.compile(r"(const )?(\w+) (\**)(\w+)")


@dataclass(frozen=True)
class Parameter:
    text: str
    name: str
    type: str
    is_const: bool
    is_pointer: bool


@dataclass(frozen=True)
class Function:
    name: str
    typedef: str
    returned: str
    parameters: list[Parameter]

    @property
    def signature(self):
        parameters = ", ".join(p.text for p in self.parameters) or "void"
        return f"{self.returned}gb_{self.name}({parameters})"


def read_parameter(text):
    match = PARAMETER.fullmatch(text)
    if not match:
        sys.exit(f"cannot read parameter: {text}")
    constant, type_name, stars, name = match.groups()
    return Parameter(text, name, type_name, bool(constant), bool(stars))


def read_functions(source):
    functions = [
        Function(name, typedef, returned, [read_parameter(p) for p in parameters.split(", ") if p])
        for name, returned, typedef, parameters in FUNCTION.findall(source)
    ]
    names = {f.name for f in functions}
    if len(names) != EXPECTED_FUNCTIONS or len(names) != len(re.findall(r"@name [a-z]\w*\n", source)):
        sys.exit(f"expected {EXPECTED_FUNCTIONS} interface functions, read {len(names)}")
    return functions


def strip_comments(source):
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
    code = re.sub(r"[ \t]+$", "", code, flags=re.M)
    return re.sub(r"\n{3,}", "\n\n", code).strip() + "\n"


def blood_parameter(parameter, has_length):
    name, type_name = parameter.name, parameter.type
    if parameter.is_pointer:
        if type_name == "char" and parameter.is_const and not has_length:
            return f"{name}: std.ffi.CStr"
        if type_name not in BUFFERS:
            return f"{name}: u64"
        mode = "" if parameter.is_const else "mut "
        return f"@ptr {mode}{name}: [{BUFFERS[type_name]}]"
    value = VALUE_POINTER.fullmatch(type_name)
    if value:
        mode = "" if value[1] == "Const" else "mut "
        return f"@ptr {mode}{name}: [u64]"
    return f"{name}: {SCALARS.get(type_name, 'u64')}"


def blood_import(function):
    has_length = any(p.name in LENGTHS for p in function.parameters)
    parameters = ", ".join(blood_parameter(p, has_length) for p in function.parameters)
    returned = function.returned.strip()
    result = "" if returned == "void" else f" -> {SCALARS.get(returned, 'u64')}"
    return f'    priv fn {function.name}({parameters}){result} = "gb_{function.name}";'


def interface_blood(functions):
    return "\n".join(["namespace redot", "", "pub extern service Interface {", *map(blood_import, functions), "}", ""])


def interface_h(functions):
    return "\n".join(
        [
            "#pragma once",
            '#include "gdextension_interface.h"',
            "",
            "GDExtensionBool gb_interface_load(GDExtensionInterfaceGetProcAddress p_get_proc_address);",
            *(f"extern {f.typedef} gb_p_{f.name};" for f in functions),
            *(f"{f.signature};" for f in functions),
            "",
        ]
    )


def load_line(function):
    lookup = f'({function.typedef})(void *)p_get_proc_address("{function.name}")'
    return f"\tif (!(gb_p_{function.name} = {lookup})) return 0;"


def forwarder(function):
    keyword = "" if function.returned.strip() == "void" else "return "
    arguments = ", ".join(p.name for p in function.parameters)
    return f"\n{function.signature} {{\n\t{keyword}gb_p_{function.name}({arguments});\n}}"


def interface_c(functions):
    return "\n".join(
        [
            '#include "interface.h"',
            "",
            *(f"{f.typedef} gb_p_{f.name};" for f in functions),
            "",
            "GDExtensionBool gb_interface_load(GDExtensionInterfaceGetProcAddress p_get_proc_address) {",
            *map(load_line, functions),
            "\treturn 1;",
            "}",
            *map(forwarder, functions),
            "",
        ]
    )


def main():
    source = HEADER.read_text(encoding="utf-8")
    functions = read_functions(source)
    outputs = {
        "glue/gdextension_interface.h": strip_comments(source),
        "glue/interface.h": interface_h(functions),
        "glue/interface.c": interface_c(functions),
        "interface.blood": interface_blood(functions),
    }
    for name, text in outputs.items():
        (PACKAGE / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"redot/{name}: {len(text):,} bytes")


if __name__ == "__main__":
    main()
