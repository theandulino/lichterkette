#pragma once

#include <stdint.h>
#include <sys/time.h>

/** Aktuelle Wall-Clock-Zeit in Unix-Millisekunden. */
static inline int64_t lk_now_ms(void)
{
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (int64_t)tv.tv_sec * 1000 + tv.tv_usec / 1000;
}
