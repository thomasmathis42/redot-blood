# redot-blood

Write Redot classes in [Blood](https://github.com/anomalyco/blood) and load them as a GDExtension.

**This is a proof of concept.** Blood is pre-alpha and breaks compatibility between versions, so don't build a real game on it yet.

```blood
fn Swarm.process(mut swarm: Swarm, delta: f64) needs { redot.Engine } {
    swarm.elapsed += delta
    swarm.body.as_canvas_item().queue_redraw()
}

library.class("Swarm", "Node2D", Swarm.new) { class =>
    class.key(SWARM)
    redot.Node.on_process(mut class, Swarm.process)
    class.property("radius", { swarm => swarm.radius }, { swarm, value => swarm.radius = value })
}
```

The class then works like any other: put it in a scene, edit its properties in the Inspector, and call it from GDScript. `demo/swarm.blood` is the full version.

## What works

- Classes, methods, default arguments, static methods, properties, signals, constants, enums and engine callbacks such as `_ready`, `_process` and `_draw`.
- Bindings are generated for every engine class, built-in type and utility function in Redot 26.2, including the functions only Redot has. The tests confirm that Redot 26.2 and 26.3 can find every engine method and utility function. Only the ones the demo uses have actually been called.
- A Blood error inside a method is reported in Redot with its file and line. The game keeps running, but that object stops working.

## Versions

| Part | Version |
|---|---|
| Redot | Bindings come from 26.2 and run on 26.2 and 26.3 |
| Blood | 0.0.23 exactly |
| Platform | Windows x86-64 |

## Build

You need Python 3 (only 3.14 has been tested), Blood 0.0.23, LLVM (`clang` and `lld-link`), and the Visual Studio C++ Build Tools with a Windows SDK.

```powershell
$env:REDOT_API_BIN = "<Redot 26.2 console editor>"
$env:REDOT_BIN = "<console editors to test, separated by ;>"
$env:BLOOD_BIN = "<blood.exe>"
$env:BLOOD_LLVM = "<folder holding clang.exe and lld-link.exe>"

python tools/dev.py dump
python tools/dev.py generate
python tools/dev.py build
python tools/dev.py test
```

Then open `demo/project` in Redot. The generated bindings are about 13 MB and are not committed.

## Known problems

- **Redot 26.3 can crash when the editor closes.** The official 26.3 editor does this with any extension that registers classes. The import has finished by then, and running games are not affected. The tests report it separately.
- **The DLL stays loaded until Redot exits.** Blood 0.0.23 crashes the process at exit if its DLL was unloaded first, so the glue prevents unloading. Restart Redot after a rebuild.
- **Avoid wrapping `redot.this()` in a `Variant` inside a `RefCounted` class's constructor.** Redot 26.x has not taken its first reference at that point, so the object would probably be freed. This comes from reading how Redot counts references and has not been reproduced.
- Blood classes don't run inside the editor, and an object can only be used on the thread that created it.
- Exported games, Linux and macOS are untested.

## How it differs from godot-blood

- Bindings are generated from Redot, in the `redot` namespace.
- Class registration and object creation use the Godot 4.5 interface that Redot 26.x has, including its reference-counting rules.
- The function tables are sized from the API. The original fixed size was too small for Redot's extra functions.
- Windows support, which godot-blood does not have.

MIT licensed. See [NOTICE.md](NOTICE.md) for credits.
