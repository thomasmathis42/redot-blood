extends SceneTree

func _init() -> void:
	var check := BloodCheck.new()
	var total := 0
	var missing := 0
	for line in FileAccess.get_file_as_string("res://resolve.tsv").strip_edges().split("\n"):
		var row := line.split("\t")
		total += 1
		if not check.resolve(row[0], row[1], row[2], row[3].to_int()):
			missing += 1
			print("missing: ", line)
	var expected := sigmoid(0.5) + remap_default(5.0, 0.0, 10.0, 0.0, 100.0, 0.0)
	var same := is_equal_approx(check.redot_only(0.5), expected)
	print("resolved %d of %d, Redot-only functions match: %s" % [total - missing, total, same])
	var ok := total > 14000 and missing == 0 and same
	print("RESOLVE ", "PASS" if ok else "FAIL")
	quit(0 if ok else 1)
