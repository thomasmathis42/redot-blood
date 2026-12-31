extends SceneTree

var shared := BloodProbe.new()

func work() -> int:
	var total := 0
	for i in 1000:
		total += BloodProbe.new().add(i, 1)
	print("thread greeting: ", BloodProbe.new().greet("thread"))
	print("main thread object used from another thread returned ", shared.add(2, 3))
	return total

func _init() -> void:
	var thread := Thread.new()
	thread.start(work)
	var total: int = thread.wait_to_finish()
	print("main thread object used from main thread returned ", shared.add(2, 3))
	print("THREAD ", "PASS" if total == 500500 and shared.add(2, 3) == 5 else "FAIL")
	quit()
