#include "interface.h"

#include <stdatomic.h>
#include <stdlib.h>

enum {
	SLOTS = 4096,
	MAX_ARGS = 8,
	VARIANT_WORDS = 3,
};

static _Atomic(void *) handles[SLOTS];

void gb_destroy(uint32_t type, void *value);
void gb_default_value(uint32_t type, void *value);

static uint64_t string_name(const char *text, size_t length) {
	uint64_t name = 0;
	gb_p_string_name_new_with_utf8_chars_and_len(&name, text, (GDExtensionInt)length);
	return name;
}

uint64_t gb_builtin_method(uint32_t slot, uint32_t type, const char *name, size_t length, int64_t hash) {
	void *handle = atomic_load_explicit(&handles[slot], memory_order_acquire);
	if (__builtin_expect(!handle, 0)) {
		uint64_t key = string_name(name, length);
		handle = gb_p_variant_get_ptr_builtin_method(type, &key, hash);
		gb_destroy(GDEXTENSION_VARIANT_TYPE_STRING_NAME, &key);
		if (handle) atomic_store_explicit(&handles[slot], handle, memory_order_release);
	}
	return (uint64_t)handle;
}

uint64_t gb_builtin_constructor(uint32_t slot, uint32_t type, int32_t index) {
	void *handle = atomic_load_explicit(&handles[slot], memory_order_acquire);
	if (__builtin_expect(!handle, 0)) {
		handle = gb_p_variant_get_ptr_constructor(type, index);
		if (handle) atomic_store_explicit(&handles[slot], handle, memory_order_release);
	}
	return (uint64_t)handle;
}

uint64_t gb_builtin_operator(uint32_t slot, uint32_t code, uint32_t left, uint32_t right) {
	void *handle = atomic_load_explicit(&handles[slot], memory_order_acquire);
	if (__builtin_expect(!handle, 0)) {
		handle = gb_p_variant_get_ptr_operator_evaluator(code, left, right);
		if (handle) atomic_store_explicit(&handles[slot], handle, memory_order_release);
	}
	return (uint64_t)handle;
}

uint64_t gb_builtin_getter(uint32_t slot, uint32_t type, const char *name, size_t length) {
	void *handle = atomic_load_explicit(&handles[slot], memory_order_acquire);
	if (__builtin_expect(!handle, 0)) {
		uint64_t key = string_name(name, length);
		handle = gb_p_variant_get_ptr_getter(type, &key);
		gb_destroy(GDEXTENSION_VARIANT_TYPE_STRING_NAME, &key);
		if (handle) atomic_store_explicit(&handles[slot], handle, memory_order_release);
	}
	return (uint64_t)handle;
}

uint64_t gb_builtin_setter(uint32_t slot, uint32_t type, const char *name, size_t length) {
	void *handle = atomic_load_explicit(&handles[slot], memory_order_acquire);
	if (__builtin_expect(!handle, 0)) {
		uint64_t key = string_name(name, length);
		handle = gb_p_variant_get_ptr_setter(type, &key);
		gb_destroy(GDEXTENSION_VARIANT_TYPE_STRING_NAME, &key);
		if (handle) atomic_store_explicit(&handles[slot], handle, memory_order_release);
	}
	return (uint64_t)handle;
}

uint64_t gb_builtin_index_getter(uint32_t slot, uint32_t type) {
	void *handle = atomic_load_explicit(&handles[slot], memory_order_acquire);
	if (__builtin_expect(!handle, 0)) {
		handle = gb_p_variant_get_ptr_indexed_getter(type);
		if (handle) atomic_store_explicit(&handles[slot], handle, memory_order_release);
	}
	return (uint64_t)handle;
}

uint64_t gb_builtin_index_setter(uint32_t slot, uint32_t type) {
	void *handle = atomic_load_explicit(&handles[slot], memory_order_acquire);
	if (__builtin_expect(!handle, 0)) {
		handle = gb_p_variant_get_ptr_indexed_setter(type);
		if (handle) atomic_store_explicit(&handles[slot], handle, memory_order_release);
	}
	return (uint64_t)handle;
}

uint64_t gb_builtin_key_getter(uint32_t slot, uint32_t type) {
	void *handle = atomic_load_explicit(&handles[slot], memory_order_acquire);
	if (__builtin_expect(!handle, 0)) {
		handle = gb_p_variant_get_ptr_keyed_getter(type);
		if (handle) atomic_store_explicit(&handles[slot], handle, memory_order_release);
	}
	return (uint64_t)handle;
}

uint64_t gb_builtin_key_setter(uint32_t slot, uint32_t type) {
	void *handle = atomic_load_explicit(&handles[slot], memory_order_acquire);
	if (__builtin_expect(!handle, 0)) {
		handle = gb_p_variant_get_ptr_keyed_setter(type);
		if (handle) atomic_store_explicit(&handles[slot], handle, memory_order_release);
	}
	return (uint64_t)handle;
}

static inline void point(const void **pointers, const uint64_t *args, const uint32_t *offsets, size_t count) {
	if (__builtin_expect(count > MAX_ARGS, 0)) abort();
	for (size_t i = 0; i < count; i++) pointers[i] = args + offsets[i];
}

static const void **point_variants(const uint64_t *variants, size_t count) {
	const void **pointers = malloc((count + 1) * sizeof(void *));
	if (!pointers) abort();
	for (size_t i = 0; i < count; i++) pointers[i] = variants + i * VARIANT_WORDS;
	return pointers;
}

void gb_method_call(uint64_t function, void *base, uint64_t *ret, const uint64_t *args, const uint32_t *offsets, size_t count) {
	const void *pointers[MAX_ARGS];
	point(pointers, args, offsets, count);
	((GDExtensionPtrBuiltInMethod)function)(base, pointers, ret, (int32_t)count);
}

void gb_method_call_variadic(uint64_t function, void *base, uint64_t *ret, const uint64_t *variants, size_t words) {
	size_t count = words / VARIANT_WORDS;
	const void **pointers = point_variants(variants, count);
	((GDExtensionPtrBuiltInMethod)function)(base, pointers, ret, (int32_t)count);
	free(pointers);
}

void gb_utility_call_variadic(uint64_t function, uint64_t *ret, const uint64_t *variants, size_t words) {
	size_t count = words / VARIANT_WORDS;
	const void **pointers = point_variants(variants, count);
	((GDExtensionPtrUtilityFunction)function)(ret, pointers, (int32_t)count);
	free(pointers);
}

void gb_constructor_call(uint64_t function, uint64_t *ret, const uint64_t *args, const uint32_t *offsets, size_t count) {
	const void *pointers[MAX_ARGS];
	point(pointers, args, offsets, count);
	((GDExtensionPtrConstructor)function)(ret, pointers);
}

void gb_operator_call(uint64_t function, const void *left, const void *right, uint64_t *ret) {
	((GDExtensionPtrOperatorEvaluator)function)(left, right, ret);
}

void gb_member_get(uint64_t function, const void *base, uint64_t *ret) {
	((GDExtensionPtrGetter)function)(base, ret);
}

void gb_member_set(uint64_t function, void *base, const uint64_t *value) {
	((GDExtensionPtrSetter)function)(base, value);
}

void gb_index_get(uint64_t function, const void *base, int64_t index, uint64_t *ret) {
	((GDExtensionPtrIndexedGetter)function)(base, index, ret);
}

void gb_index_set(uint64_t function, void *base, int64_t index, const uint64_t *value) {
	((GDExtensionPtrIndexedSetter)function)(base, index, value);
}

void gb_key_get(uint64_t function, const void *base, const uint64_t *key, uint64_t *ret) {
	((GDExtensionPtrKeyedGetter)function)(base, key, ret);
}

void gb_key_set(uint64_t function, void *base, const uint64_t *key, const uint64_t *value) {
	((GDExtensionPtrKeyedSetter)function)(base, key, value);
}

void gb_builtin_default(uint32_t type, uint64_t *ret) {
	gb_default_value(type, ret);
}
