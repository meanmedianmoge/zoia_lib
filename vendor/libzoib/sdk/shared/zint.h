/* Freestanding builds cannot assume system headers. Native loader tests
 * also use -ffreestanding, so pointer width must come from the compiler. */
#ifndef ZOIB_ZINT_H
#define ZOIB_ZINT_H

#if __STDC_HOSTED__
#include <stdint.h>
#else
typedef signed char int8_t;
typedef unsigned char uint8_t;
typedef short int16_t;
typedef unsigned short uint16_t;
typedef int int32_t;
typedef unsigned int uint32_t;
typedef long long int64_t;
typedef unsigned long long uint64_t;
typedef __UINTPTR_TYPE__ uintptr_t;
#endif

#define ZOIB_ASSERT(c, m) typedef char m[(c) ? 1 : -1]

#endif
