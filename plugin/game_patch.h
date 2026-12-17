#pragma once

#include <windows.h>
#include <cstdint>
#include <cstring>

#include "extra_characters.h"

// True if the call instruction at callRva currently calls targetRva
inline bool CallTargets(uintptr_t callRva, uintptr_t targetRva)
{
    const uint8_t* call = GameAddress(callRva);
    int32_t offset;
    memcpy(&offset, call + 1, sizeof offset);
    return call[0] == 0xE8 && call + 5 + offset == GameAddress(targetRva);
}

inline void RedirectCall(uintptr_t callRva, const void* replacement)
{
    uint8_t* call = GameAddress(callRva);
    const int32_t offset = static_cast<int32_t>(static_cast<const uint8_t*>(replacement) - (call + 5));
    DWORD oldProtection;
    VirtualProtect(call + 1, sizeof offset, PAGE_EXECUTE_READWRITE, &oldProtection);
    memcpy(call + 1, &offset, sizeof offset);
    VirtualProtect(call + 1, sizeof offset, oldProtection, &oldProtection);
    FlushInstructionCache(GetCurrentProcess(), call, 5);
}
