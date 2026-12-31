#include "interface.h"
#include "class_slots.h"

#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>

enum {
	MAX_ARGS = 16,
	VARIANT_WORDS = 3,
	MESSAGE_SIZE = 256,
	NOTIFICATION_POSTINITIALIZE = 0,
	TYPE_OBJECT = GDEXTENSION_VARIANT_TYPE_OBJECT,
	TYPE_STRING_NAME = GDEXTENSION_VARIANT_TYPE_STRING_NAME,
	TYPE_VARIANT = GDEXTENSION_VARIANT_TYPE_VARIANT_MAX,
};

typedef uint64_t StringName;

static _Atomic GDExtensionMethodBindPtr methods[METHOD_SLOTS];
static _Atomic(void *) tags[CLASS_SLOTS];
static _Atomic GDExtensionObjectPtr singletons[CLASS_SLOTS];
static _Atomic StringName class_names[CLASS_SLOTS];

void gb_destroy(uint32_t type, void *value);
void gb_object_retain(uint64_t object);
uint64_t gb_class_cast(uint32_t slot, const char *name, size_t length, uint64_t object);
void gb_default_value(uint32_t type, void *value);

static StringName string_name(const char *text, size_t length) {
	StringName name = 0;
	gb_p_string_name_new_with_utf8_chars_and_len(&name, text, (GDExtensionInt)length);
	return name;
}

__attribute__((noinline, cold))
static void report(const char *problem, const char *class_name, size_t class_length, const char *name, size_t length) {
	char message[MESSAGE_SIZE];
	snprintf(message, sizeof(message), "%.*s.%.*s", (int)class_length, class_name, (int)length, name);
	gb_p_print_error_with_message(message, problem, "Blood", "", 0, 0);
}

static void set_default(uint32_t type, uint64_t *value) {
	if (type == GDEXTENSION_VARIANT_TYPE_NIL || type == TYPE_OBJECT || type == TYPE_VARIANT) return;
	gb_default_value(type, value);
}

__attribute__((noinline, cold))
static GDExtensionMethodBindPtr find_slow(uint32_t slot, const char *class_name, size_t class_length, const char *name, size_t length, int64_t hash) {
	StringName class_key = string_name(class_name, class_length);
	StringName key = string_name(name, length);
	GDExtensionMethodBindPtr method = gb_p_classdb_get_method_bind(&class_key, &key, hash);
	gb_destroy(TYPE_STRING_NAME, &class_key);
	gb_destroy(TYPE_STRING_NAME, &key);
	if (method) atomic_store_explicit(&methods[slot], method, memory_order_release);
	else report("Redot has no such method", class_name, class_length, name, length);
	return method;
}

static inline GDExtensionMethodBindPtr find(uint32_t slot, const char *class_name, size_t class_length, const char *name, size_t length, int64_t hash) {
	if (__builtin_expect(slot >= METHOD_SLOTS, 0)) abort();
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect(!method, 0)) return find_slow(slot, class_name, class_length, name, length, hash);
	return method;
}

static inline void ptrcall(GDExtensionMethodBindPtr method, uint64_t object, const uint64_t *args, const uint32_t *offsets, size_t count, uint32_t return_type, uint64_t *ret) {
	if (__builtin_expect(!method, 0)) {
		set_default(return_type, ret);
		return;
	}
	if (__builtin_expect(count > MAX_ARGS, 0)) abort();
	const void *pointers[MAX_ARGS];
	for (size_t i = 0; i < count; i++) pointers[i] = args + offsets[i];
	if (return_type == GDEXTENSION_VARIANT_TYPE_ARRAY || return_type == GDEXTENSION_VARIANT_TYPE_DICTIONARY) set_default(return_type, ret);
	gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, pointers, ret);
}

void gb_classes_shutdown(void) {
	for (size_t i = 0; i < CLASS_SLOTS; i++) {
		StringName key = atomic_exchange_explicit(&class_names[i], 0, memory_order_acq_rel);
		if (key) gb_destroy(TYPE_STRING_NAME, &key);
	}
}

void gb_class_call(uint32_t slot, const char *class_name, size_t class_length, const char *name, size_t length, int64_t hash, uint64_t object, const uint64_t *args, const uint32_t *offsets, size_t count, uint32_t return_type, uint64_t *ret) {
	if (__builtin_expect(!object, 0)) {
		report("The object is null", class_name, class_length, name, length);
		set_default(return_type, ret);
		return;
	}
	GDExtensionMethodBindPtr method = find(slot, class_name, class_length, name, length, hash);
	ptrcall(method, object, args, offsets, count, return_type, ret);
}

void gb_class_call_static(uint32_t slot, const char *class_name, size_t class_length, const char *name, size_t length, int64_t hash, const uint64_t *args, const uint32_t *offsets, size_t count, uint32_t return_type, uint64_t *ret) {
	ptrcall(find(slot, class_name, class_length, name, length, hash), 0, args, offsets, count, return_type, ret);
}

uint8_t gb_class_call_0_void(uint32_t slot, uint64_t object) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, NULL, NULL);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_0_ret(uint32_t slot, uint64_t object, uint64_t *ret) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, NULL, ret);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_1_void(uint32_t slot, uint64_t object, uint64_t a0) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		const void *ptrs[1] = { &a0 };
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, ptrs, NULL);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_1_ret(uint32_t slot, uint64_t object, uint64_t a0, uint64_t *ret) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		const void *ptrs[1] = { &a0 };
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, ptrs, ret);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_2_void(uint32_t slot, uint64_t object, uint64_t a0, uint64_t a1) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		const void *ptrs[2] = { &a0, &a1 };
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, ptrs, NULL);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_2_ret(uint32_t slot, uint64_t object, uint64_t a0, uint64_t a1, uint64_t *ret) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		const void *ptrs[2] = { &a0, &a1 };
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, ptrs, ret);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_2w_void(uint32_t slot, uint64_t object, uint64_t w0, uint64_t w1) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		uint64_t words[2] = { w0, w1 };
		const void *ptrs[1] = { words };
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, ptrs, NULL);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_2w_ret(uint32_t slot, uint64_t object, uint64_t w0, uint64_t w1, uint64_t *ret) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		uint64_t words[2] = { w0, w1 };
		const void *ptrs[1] = { words };
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, ptrs, ret);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_3_void(uint32_t slot, uint64_t object, uint64_t a0, uint64_t a1, uint64_t a2) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		const void *ptrs[3] = { &a0, &a1, &a2 };
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, ptrs, NULL);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_3_ret(uint32_t slot, uint64_t object, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t *ret) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		const void *ptrs[3] = { &a0, &a1, &a2 };
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, ptrs, ret);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_1_2w_void(uint32_t slot, uint64_t object, uint64_t a0, uint64_t w0, uint64_t w1) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		uint64_t words[2] = { w0, w1 };
		const void *ptrs[2] = { &a0, words };
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, ptrs, NULL);
		return 1;
	}
	return 0;
}

uint8_t gb_class_call_4_void(uint32_t slot, uint64_t object, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t a3) {
	GDExtensionMethodBindPtr method = atomic_load_explicit(&methods[slot], memory_order_acquire);
	if (__builtin_expect((object != 0) & (method != NULL), 1)) {
		const void *ptrs[4] = { &a0, &a1, &a2, &a3 };
		gb_p_object_method_bind_ptrcall(method, (GDExtensionObjectPtr)object, ptrs, NULL);
		return 1;
	}
	return 0;
}

void gb_class_call_variadic(uint32_t slot, const char *class_name, size_t class_length, const char *name, size_t length, int64_t hash, uint64_t object, const uint64_t *variants, size_t words, uint64_t *ret) {
	if (!object) report("The object is null", class_name, class_length, name, length);
	GDExtensionMethodBindPtr method = object ? find(slot, class_name, class_length, name, length, hash) : NULL;
	if (!method) return;
	size_t count = words / VARIANT_WORDS;
	const void **pointers = malloc((count + 1) * sizeof(void *));
	if (!pointers) abort();
	for (size_t i = 0; i < count; i++) pointers[i] = variants + i * VARIANT_WORDS;
	GDExtensionCallError error = { GDEXTENSION_CALL_OK, 0, 0 };
	gb_p_object_method_bind_call(method, (GDExtensionObjectPtr)object, (const GDExtensionConstVariantPtr *)pointers, (GDExtensionInt)count, ret, &error);
	free(pointers);
	if (error.error != GDEXTENSION_CALL_OK) report("Redot refused the arguments", class_name, class_length, name, length);
}

/* classdb_construct_object2 hands out a RefCounted with no owner. init_ref claims the first reference for the caller. */
static GDExtensionObjectPtr construct(StringName *key) {
	GDExtensionObjectPtr object = gb_p_classdb_construct_object2(key);
	if (object && gb_class_cast(SLOT_REF_COUNTED, "RefCounted", 10, (uint64_t)object)) gb_object_retain((uint64_t)object);
	return object;
}

uint64_t gb_class_cast(uint32_t slot, const char *name, size_t length, uint64_t object) {
	if (__builtin_expect(slot >= CLASS_SLOTS, 0)) abort();
	if (__builtin_expect(!object, 0)) return 0;
	void *tag = atomic_load_explicit(&tags[slot], memory_order_acquire);
	if (__builtin_expect(!tag, 0)) {
		StringName key = string_name(name, length);
		tag = gb_p_classdb_get_class_tag(&key);
		gb_destroy(TYPE_STRING_NAME, &key);
		if (tag) atomic_store_explicit(&tags[slot], tag, memory_order_release);
	}
	return tag ? (uint64_t)gb_p_object_cast_to((GDExtensionConstObjectPtr)object, tag) : 0;
}

uint64_t gb_class_create(const char *name, size_t length) {
	StringName key = string_name(name, length);
	GDExtensionObjectPtr object = construct(&key);
	gb_destroy(TYPE_STRING_NAME, &key);
	if (__builtin_expect(!object, 0)) return 0;
	int64_t what = NOTIFICATION_POSTINITIALIZE;
	GDExtensionBool reversed = 0;
	const void *args[2] = { &what, &reversed };
	GDExtensionMethodBindPtr notification = find(SLOT_NOTIFICATION, "Object", 6, "notification", 12, HASH_NOTIFICATION);
	gb_p_object_method_bind_ptrcall(notification, object, args, NULL);
	return (uint64_t)object;
}

uint64_t gb_class_create_slot(uint32_t slot, const char *name, size_t length) {
	if (__builtin_expect(slot >= CLASS_SLOTS, 0)) abort();
	StringName key = atomic_load_explicit(&class_names[slot], memory_order_acquire);
	if (__builtin_expect(!key, 0)) {
		StringName created = string_name(name, length);
		StringName expected = 0;
		if (atomic_compare_exchange_strong_explicit(&class_names[slot], &expected, created, memory_order_release, memory_order_acquire)) {
			key = created;
		} else {
			gb_destroy(TYPE_STRING_NAME, &created);
			key = expected;
		}
	}
	GDExtensionObjectPtr object = construct(&key);
	if (__builtin_expect(!object, 0)) return 0;
	int64_t what = NOTIFICATION_POSTINITIALIZE;
	GDExtensionBool reversed = 0;
	const void *args[2] = { &what, &reversed };
	GDExtensionMethodBindPtr notification = find(SLOT_NOTIFICATION, "Object", 6, "notification", 12, HASH_NOTIFICATION);
	gb_p_object_method_bind_ptrcall(notification, object, args, NULL);
	return (uint64_t)object;
}

uint64_t gb_class_singleton(uint32_t slot, const char *name, size_t length) {
	if (__builtin_expect(slot >= CLASS_SLOTS, 0)) abort();
	GDExtensionObjectPtr singleton = atomic_load_explicit(&singletons[slot], memory_order_acquire);
	if (__builtin_expect(!singleton, 0)) {
		StringName key = string_name(name, length);
		singleton = gb_p_global_get_singleton(&key);
		gb_destroy(TYPE_STRING_NAME, &key);
		if (singleton) atomic_store_explicit(&singletons[slot], singleton, memory_order_release);
	}
	return (uint64_t)singleton;
}

void gb_object_free(uint64_t object) {
	if (!object) return;
	if (gb_class_cast(SLOT_REF_COUNTED, "RefCounted", 10, object)) {
		gb_p_print_error_with_message("Object.free", "A reference-counted object is released, not freed", "Blood", "", 0, 0);
		return;
	}
	gb_p_object_destroy((GDExtensionObjectPtr)object);
}

void gb_object_retain(uint64_t object) {
	if (__builtin_expect(!object, 0)) return;
	GDExtensionBool is_alive = 0;
	gb_p_object_method_bind_ptrcall(find(SLOT_INIT_REF, "RefCounted", 10, "init_ref", 8, HASH_INIT_REF), (GDExtensionObjectPtr)object, NULL, &is_alive);
}

void gb_object_release(uint64_t object) {
	if (__builtin_expect(!object, 0)) return;
	GDExtensionBool is_last = 0;
	gb_p_object_method_bind_ptrcall(find(SLOT_UNREFERENCE, "RefCounted", 10, "unreference", 11, HASH_UNREFERENCE), (GDExtensionObjectPtr)object, NULL, &is_last);
	if (is_last) gb_p_object_destroy((GDExtensionObjectPtr)object);
}
