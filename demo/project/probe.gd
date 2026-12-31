extends SceneTree

func _init() -> void:
	var probe := BloodProbe.new()
	var sum := probe.add(2, 3)
	var greeting := probe.greet("Godot")
	print("add(2, 3) = ", sum)
	print("greet(\"Godot\") = ", greeting)
	var dynamic: Variant = probe
	var dynamic_sum: Variant = dynamic.add(2, 3)
	var dynamic_greeting: Variant = dynamic.greet("wörld ✓")
	print("dynamic: ", dynamic_sum, " ", dynamic_greeting)
	var ok: bool = sum == 5 and greeting == "hello Godot" and dynamic_sum == 5 and dynamic_greeting == "hello wörld ✓" and probe.greet("") == "hello "
	print("PROBE ", "PASS" if ok else "FAIL")
	quit(0 if ok else 1)
