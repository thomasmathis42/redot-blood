extends SceneTree

const FRAMES := 30
const DELTA := 1.0 / 60.0

var world: Node2D
var rover: Rover
var scout: Scout
var received: Array = []
var seen := 0
var failures := 0


func check(what: String, actual: Variant, expected: Variant) -> void:
	var same: bool = is_equal_approx(actual, expected) if actual is float else actual == expected
	if not same:
		failures += 1
	print("%s %s = %s%s" % ["ok  " if same else "FAIL", what, actual, "" if same else ", expected %s" % [expected]])


func _initialize() -> void:
	world = load("res://rover.tscn").instantiate()
	rover = world.get_node("Rover")
	scout = world.get_node("Scout")
	check("speed read from the scene file", rover.speed, 6.0)
	check("_ready calls before entering the tree", rover.readied, 0)
	rover.milestone.connect(func(count: int, unit: String) -> void:
		received.append([count, unit, rover.frames, rover.speed]))
	root.add_child(world)


func key(code: Key) -> InputEventKey:
	var event := InputEventKey.new()
	event.keycode = code
	event.pressed = true
	return event


func _process(delta: float) -> bool:
	if seen == 0:
		check("frame delta", delta, DELTA)
		root.push_input(key(KEY_SPACE))
		root.push_input(key(KEY_A))
	if seen < FRAMES:
		seen += 1
		return false
	inspect()
	world.free()
	print("SCENE ", "PASS" if failures == 0 else "FAIL")
	quit(0 if failures == 0 else 1)
	return true


func inspect() -> void:
	check("_enter_tree calls", rover.entered, 1)
	check("_ready calls", rover.readied, 1)
	check("_process calls", rover.frames, FRAMES)
	check("sum of the deltas", rover.elapsed, FRAMES * DELTA)
	check("_physics_process ran", rover.ticks >= FRAMES - 1 and rover.ticks <= FRAMES + 1, true)
	check("_input calls for the space key", rover.inputs, 1)
	check("Blood moved its own node", rover.position.is_equal_approx(Vector2(6.0 * FRAMES * DELTA, 0)), true)
	check("Blood added a child", rover.get_node("Wheel") is Node2D, true)
	check("signals with arguments, handler reads the sender", received, [[10, "frames", 10, 6.0], [20, "frames", 20, 6.0], [30, "frames", 30, 6.0]])

	rover.speed = 3.0
	check("property set from GDScript", rover.speed, 3.0)
	check("property seen by Blood", rover.state(), Rover.DRIVING)
	rover.set("speed", 0.0)
	check("property set by name", rover.state(), Rover.IDLE)
	rover.label = "wörld"
	check("text property", rover.label, "wörld")
	var prop_list := rover.get_property_list()
	var props := {}
	for item in prop_list:
		props[item.name] = item
	check("properties listed", props.has("speed") and props.has("label") and props.has("frames"), true)
	check("property hint on speed", [props["speed"].hint, props["speed"].hint_string], [PROPERTY_HINT_RANGE, "0,100,0.5"])
	check("read-only property hint", [props["label_hint"].hint, props["label_hint"].hint_string], [PROPERTY_HINT_PLACEHOLDER_TEXT, "enter name"])
	check("property group registered", [props.has("Motion"), (props["Motion"].usage & PROPERTY_USAGE_GROUP) != 0, props["Motion"].hint_string], [true, true, "motion_"])
	check("property subgroup registered", [props.has("Debug"), (props["Debug"].usage & PROPERTY_USAGE_SUBGROUP) != 0, props["Debug"].hint_string], [true, true, "debug_"])

	rover.reset()
	check("method without arguments or result", [rover.frames, rover.position], [0, Vector2.ZERO])
	check("method with eight arguments", rover.describe(1, 2.5, true, "d", Vector2(3, 4), rover, 7, "h"), "1 2.5 true d 3.0 4.0 true 7 h")
	check("method with ten arguments", rover.sum(1, 2, 3, 4, 5, 6, 7, 8, 9, 10), 55)
	check("method default args omitted both", rover.format_trip(5.0), "10.0 km")
	check("method default args omitted one", rover.format_trip(5.0, 3.0), "15.0 km")
	check("method default args all given", rover.format_trip(5.0, 3.0, "mi"), "15.0 mi")
	check("method default args via call", [rover.call("format_trip", 5.0), rover.call("format_trip", 5.0, 4.0)], ["10.0 km", "20.0 km"])
	check("static method without arguments", Rover.wheels(), 6)
	check("static method", Rover.kilometers(10.0), 16.09344)
	check("static method default args", [Rover.scale_speed(7), Rover.scale_speed(7, 3)], [70, 21])
	var method_defaults := []
	for item in ClassDB.class_get_method_list("Rover", true):
		if item.name == "format_trip":
			method_defaults = item.default_args
	check("default args reflected in ClassDB", method_defaults, [2.0, "km"])
	check("constant", Rover.MAX_SPEED, 120)
	check("enum", ClassDB.class_get_enum_constants("Rover", "State", true), PackedStringArray(["IDLE", "DRIVING"]))
	check("signal listed", ClassDB.class_get_signal("Rover", "milestone").args.map(func(item: Dictionary) -> String: return item.name), ["count", "unit"])

	rover.notification(999)
	check("custom notification on Rover", rover.notified, 1)
	scout.notification(999)
	check("custom notification on Scout and parent", [scout.notified, scout.scout_notified, scout.order_parent_first], [1, 1, true])
	check("_to_string on Rover", str(rover), "Rover(wörld)")
	check("_to_string inherited by Scout", str(scout), "Rover(scout)")

	var counted: RefCounted = rover.counted()
	check("counted object from Blood", counted.get_reference_count(), 1)
	var passed: RefCounted = rover.pass_object(counted)
	check("counted object through Blood", [passed == counted, counted.get_reference_count()], [true, 2])
	var untyped: Variant = rover
	passed = untyped.pass_object(counted)
	check("counted object through an untyped call", counted.get_reference_count(), 2)
	check("null object through Blood", rover.pass_object(null), null)

	check("Blood class extends Blood class", scout is Rover and scout.label == "scout", true)
	check("override calls the parent", [scout.readied, scout.range], [1, 100])
	check("inherited _process", [scout.frames, scout.parent_frames()], [FRAMES, FRAMES])
	check("inherited class moved its own node", scout.position.is_equal_approx(Vector2(12.0 * FRAMES * DELTA, 0)), true)

	var route := Route.new()
	for point in 4:
		route.add_point(point, Vector2(point, 0))
	route.connect_points(0, 1)
	route.connect_points(1, 3)
	route.connect_points(0, 2)
	route.connect_points(2, 3)
	check("callback with arguments and a result", route.get_id_path(0, 3), PackedInt64Array([0, 2, 3]))
	check("callback used by the engine", route.calls > 0, true)
	check("default _to_string when unregistered", str(route).begins_with("<Route#"), true)

	var tex := SolidTexture.new()
	check("_to_string on SolidTexture", str(tex), "SolidTexture(4x3)")
	var img := tex.get_layer_data(0)
	check("RefCounted virtual return factory", [img != null, img.get_width(), img.get_height(), img.get_reference_count()], [true, 4, 3, 1])
	tex.mode = 1
	var img2 := tex.get_layer_data(0)
	check("RefCounted virtual return new", [img2 != null, img2.get_reference_count()], [true, 1])
	tex.mode = 2
	var img3 := tex.get_layer_data(0)
	check("RefCounted virtual return null", img3 == null, true)

	var doom := DoomNode.new()
	var saw_null := doom.free_self()
	check("self-free during lend(direct)", [saw_null, is_instance_valid(doom)], [true, false])

	var doom2 := DoomNode.new()
	var cb_ran := [false]
	var cb_saw_null := doom2.run_and_survive(func() -> void:
		cb_ran[0] = true
		doom2.free())
	check("self-free during lend(callback)", [cb_ran[0], cb_saw_null, is_instance_valid(doom2)], [true, true, false])

	world.remove_child(rover)
	check("_exit_tree calls", rover.exited, 1)
	world.add_child(rover)
	check("_enter_tree again, _ready only once", [rover.entered, rover.readied], [2, 1])
