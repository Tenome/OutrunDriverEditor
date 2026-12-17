// The game loads this as dsound.dll. Every call is passed on to Windows' own dsound.dll.

#include <windows.h>

void StartExtraCharacters();
void StartExtraCars();

#define DSOUND_FUNCTIONS(apply) \
    apply(DirectSoundCreate) apply(DirectSoundEnumerateA) apply(DirectSoundEnumerateW) \
    apply(DllCanUnloadNow) apply(DllGetClassObject) apply(DirectSoundCaptureCreate) \
    apply(DirectSoundCaptureEnumerateA) apply(DirectSoundCaptureEnumerateW) apply(GetDeviceID) \
    apply(DirectSoundFullDuplexCreate) apply(DirectSoundCreate8) apply(DirectSoundCaptureCreate8)

extern "C" {
#define DEFINE_FORWARDER(name)                                              \
    FARPROC real_##name = nullptr;                                          \
    __declspec(naked) void proxy_##name() { __asm { jmp dword ptr [real_##name] } }
DSOUND_FUNCTIONS(DEFINE_FORWARDER)
}

static void LoadRealDsound()
{
    char path[MAX_PATH];
    GetSystemDirectoryA(path, sizeof path);
    lstrcatA(path, "\\dsound.dll");
    HMODULE real = LoadLibraryA(path);
#define FIND_REAL(name) real_##name = GetProcAddress(real, #name);
    DSOUND_FUNCTIONS(FIND_REAL)
}

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(instance);
        LoadRealDsound();
        StartExtraCharacters();
        StartExtraCars();
    }
    return TRUE;
}
