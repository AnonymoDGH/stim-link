#pragma once
#include <stdint.h>
typedef uint32_t u32;
typedef uint8_t u8;
static inline void InvalidDCache(void *a, void *b) { (void)a; (void)b; }
