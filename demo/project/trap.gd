extends SceneTree

func _init() -> void:
	var probe := BloodProbe.new()
	var before := probe.add(1, 1)
	var overflow := probe.add(9223372036854775807, 1)
	var same_object := probe.add(1, 1)
	probe = BloodProbe.new()
	var inside := probe.item(1)
	var outside := probe.item(7)
	var fresh := BloodProbe.new().add(2, 3)
	print("before %d, overflow %d, same object %d, inside %d, outside %d, new object %d" % [before, overflow, same_object, inside, outside, fresh])
	var ok: bool = [before, overflow, same_object, inside, outside, fresh] == [2, 0, 0, 20, 0, 5]
	print("TRAP ", "PASS" if ok else "FAIL")
	quit(0 if ok else 1)
