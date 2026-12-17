// Extra cars for OutRun 2006: Coast 2 Coast.
//
// The car select screen's list is built into the game, so a custom car cannot be a new
// entry. Instead it shares an entry with a car of the game: pressing the left stick in (or the P key) on
// that entry steps through the original car and the extras that borrow it.
//
// The game loads a car's model from a table of file paths, the same table the extra
// characters use. Stepping to a car points that car's entry at the chosen model file. The
// highlighted car is then taken off the screen and unloaded, and the game's own loader
// fetches it again from the new path.
//
// Cars are listed in extra_cars.ini:
//   [Hornet]
//   base=dino                          the car it replaces, as in Cars\obj_plcar_<base>_pmt.sz
//   model=custom_cars\Hornet\model.sz  relative to the game folder
//   model_tuned=custom_cars\Hornet\model_t.sz  optional, for the tuned version of the base car

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <map>
#include <string>
#include <vector>

#include "game_patch.h"

namespace {

constexpr uintptr_t ModelPathTableRva = 0x233558;   // const char* per model set number
constexpr uintptr_t ModelSetOfCarRva = 0x1B2FE0;    // per car, 8 bytes each, starting with its model set
constexpr uintptr_t LineupRva = 0x28EA10;           // car select entry -> car
constexpr uintptr_t LoaderRva = 0x43039C;           // the three cars the select screen keeps loaded
constexpr uintptr_t UnloadModelSetRva = 0x48990;
constexpr uintptr_t HideCarRva = 0x8C260;
constexpr uintptr_t ShowCarRva = 0x8C3F0;           // called every frame by both car lists
constexpr uintptr_t ShowCarCallRvas[] = { 0xD4E7D, 0xD54EE };

constexpr int CarCount = 30;
constexpr int LoaderSlotCount = 3;
constexpr int LoaderFirstSlot = 5, LoaderSlotSize = 3;   // in ints: car, then state
constexpr int LoaderSlotLoaded = 3;
constexpr int LoaderSlotEmpty = 0x1E;
constexpr int TunedSuffixLength = 2;                     // "_t"

struct ExtraCar {
    std::string name;
    std::string model;          // for the base car; starts with a backslash
    std::string tunedModel;     // empty if the tuned car keeps its own
};

struct CarFamily {
    std::string base;
    std::vector<ExtraCar> extras;
    int picked = -1;            // index into extras, or -1 for the game's own car
};

struct CarEntry {
    int family = -1;
    bool tuned = false;
    int modelSet = 0;
    const char* originalPath = nullptr;
};

std::vector<CarFamily> families;
CarEntry cars[CarCount];

std::string PickFile()
{
    return GameFolder() + "\\extra_cars_picked.ini";
}

const char** ModelPathEntry(int modelSet)
{
    return reinterpret_cast<const char**>(GameAddress(ModelPathTableRva)) + modelSet;
}

int ModelSetOfCar(int car)
{
    return reinterpret_cast<const int*>(GameAddress(ModelSetOfCarRva))[car * 2];
}

int* LoaderSlot(int slot)
{
    return reinterpret_cast<int*>(GameAddress(LoaderRva)) + LoaderFirstSlot + slot * LoaderSlotSize;
}

std::string ReadSetting(const char* section, const char* key, const std::string& ini)
{
    char value[MAX_PATH];
    GetPrivateProfileStringA(section, key, "", value, sizeof value, ini.c_str());
    return value;
}

bool GameFileExists(const std::string& path)
{
    return !path.empty() && GetFileAttributesA((GameFolder() + "\\" + path).c_str()) != INVALID_FILE_ATTRIBUTES;
}

// "\CARS\obj_plcar_dino_t_pmt.sz" -> "dino_t"
bool CarNameInPath(const char* path, std::string& name)
{
    if (IsBadStringPtrA(path, MAX_PATH))
        return false;
    const std::string text = path;
    const std::string start = "obj_plcar_", end = "_pmt.sz";
    const size_t from = text.find(start);
    const size_t to = text.rfind(end);
    if (from == std::string::npos || to == std::string::npos || to < from + start.size())
        return false;
    name = text.substr(from + start.size(), to - from - start.size());
    return true;
}

bool FindCars()
{
    for (int car = 0; car < CarCount; car++) {
        cars[car].modelSet = ModelSetOfCar(car);
        cars[car].originalPath = *ModelPathEntry(cars[car].modelSet);
        std::string name;
        if (!CarNameInPath(cars[car].originalPath, name))
            return false;
        cars[car].tuned = name.size() > TunedSuffixLength && name.substr(name.size() - TunedSuffixLength) == "_t";
        const std::string base = cars[car].tuned ? name.substr(0, name.size() - TunedSuffixLength) : name;
        cars[car].family = -1;
        for (size_t i = 0; i < families.size(); i++)
            if (families[i].base == base)
                cars[car].family = static_cast<int>(i);
    }
    return true;
}

void LoadFamilies()
{
    const std::string ini = GameFolder() + "\\extra_cars.ini";
    char sections[4096];
    GetPrivateProfileSectionNamesA(sections, sizeof sections, ini.c_str());

    for (const char* section = sections; *section; section += strlen(section) + 1) {
        const std::string base = ReadSetting(section, "base", ini);
        const std::string model = ReadSetting(section, "model", ini);
        const std::string tuned = ReadSetting(section, "model_tuned", ini);
        if (!GameFileExists(model)) {
            Log("car '%s' skipped: missing model '%s'", section, model.c_str());
            continue;
        }
        auto family = std::find_if(families.begin(), families.end(),
                                   [&](const CarFamily& f) { return f.base == base; });
        if (family == families.end()) {
            families.push_back({ base, {}, -1 });
            family = families.end() - 1;
        }
        family->extras.push_back({ section, "\\" + model, GameFileExists(tuned) ? "\\" + tuned : "" });
        Log("car '%s': a new look for %s", section, base.c_str());
    }
}

void RestorePicks()
{
    for (CarFamily& family : families) {
        const std::string name = ReadSetting("picked", family.base.c_str(), PickFile());
        for (size_t i = 0; i < family.extras.size(); i++)
            if (family.extras[i].name == name)
                family.picked = static_cast<int>(i);
    }
}

void SavePick(const CarFamily& family)
{
    const std::string name = family.picked < 0 ? "" : family.extras[family.picked].name;
    WritePrivateProfileStringA("picked", family.base.c_str(), name.c_str(), PickFile().c_str());
}

void PointCarsAtPickedModels()
{
    for (const CarEntry& car : cars) {
        const char* wanted = car.originalPath;
        if (car.family >= 0 && families[car.family].picked >= 0) {
            const ExtraCar& extra = families[car.family].extras[families[car.family].picked];
            const std::string& model = car.tuned ? extra.tunedModel : extra.model;
            if (!model.empty())
                wanted = model.c_str();
        }
        if (*ModelPathEntry(car.modelSet) != wanted) {
            *ModelPathEntry(car.modelSet) = wanted;
            Log("model set %d now loads %s", car.modelSet, wanted);
        }
    }
}

// ---- buttons

using XInputGetStateFunction = DWORD(WINAPI*)(DWORD, void*);

bool GamepadLeftStickIsPressed()
{
    struct State { DWORD packet; WORD buttons; BYTE triggers[2]; SHORT sticks[4]; };
    constexpr WORD ButtonLeftStick = 0x0040;
    static XInputGetStateFunction getState = [] {
        HMODULE library = LoadLibraryA("xinput1_4.dll");
        if (!library)
            library = LoadLibraryA("xinput9_1_0.dll");
        return library ? reinterpret_cast<XInputGetStateFunction>(GetProcAddress(library, "XInputGetState")) : nullptr;
    }();
    for (DWORD pad = 0; getState && pad < 4; pad++) {
        State state;
        if (getState(pad, &state) == ERROR_SUCCESS && (state.buttons & ButtonLeftStick))
            return true;
    }
    return false;
}

bool GameHasFocus()
{
    DWORD owner = 0;
    GetWindowThreadProcessId(GetForegroundWindow(), &owner);
    return owner == GetCurrentProcessId();
}

bool NextCarButtonWasPressed()
{
    static bool wasDown = false;
    const bool isDown = GameHasFocus() && ((GetAsyncKeyState('P') & 0x8000) || GamepadLeftStickIsPressed());
    const bool pressed = isDown && !wasDown;
    wasDown = isDown;
    return pressed;
}

// ---- the car select screen

struct CarCursor {          // the screen's record of the car it shows
    int shown;
    int lineupEntry;
};

// The game must have finished loading the car; the press is ignored until then
int* LoadedSlotOf(int car)
{
    for (int slot = 0; slot < LoaderSlotCount; slot++)
        if (LoaderSlot(slot)[0] == car && LoaderSlot(slot)[1] == LoaderSlotLoaded)
            return LoaderSlot(slot);
    return nullptr;
}

void ShowNextLookOfHighlightedCar(CarCursor* cursor)
{
    const int car = reinterpret_cast<const int*>(GameAddress(LineupRva))[cursor->lineupEntry];
    CarFamily* family = cars[car].family >= 0 ? &families[cars[car].family] : nullptr;
    int* slot = family ? LoadedSlotOf(car) : nullptr;
    if (!slot)
        return;

    family->picked = family->picked + 1 < static_cast<int>(family->extras.size()) ? family->picked + 1 : -1;
    SavePick(*family);
    PointCarsAtPickedModels();
    Log("car %d now shows %s", car, family->picked < 0 ? "the original" : family->extras[family->picked].name.c_str());

    // Taking the car off the screen and unloading it makes the game load it again
    reinterpret_cast<void(__thiscall*)(CarCursor*)>(GameAddress(HideCarRva))(cursor);
    reinterpret_cast<void(__cdecl*)(int)>(GameAddress(UnloadModelSetRva))(cars[car].modelSet);
    slot[0] = LoaderSlotEmpty;
    slot[1] = 0;
    MessageBeep(MB_OK);
}

void __fastcall OnShowCar(CarCursor* cursor, void*)
{
    if (NextCarButtonWasPressed())
        ShowNextLookOfHighlightedCar(cursor);
    reinterpret_cast<void(__thiscall*)(CarCursor*)>(GameAddress(ShowCarRva))(cursor);
}

bool InstallCarSelectHooks()
{
    for (uintptr_t call : ShowCarCallRvas)
        if (!CallTargets(call, ShowCarRva))
            return false;
    for (uintptr_t call : ShowCarCallRvas)
        RedirectCall(call, reinterpret_cast<const void*>(&OnShowCar));
    return true;
}

DWORD WINAPI Run(void*)
{
    LoadFamilies();
    if (families.empty())
        return 0;
    if (!FindCars()) {
        Log("this is not the expected build of the game; no extra cars");
        return 0;
    }
    RestorePicks();
    PointCarsAtPickedModels();
    if (!InstallCarSelectHooks())
        Log("the car select screen is not the expected one; extra cars cannot be picked");
    return 0;
}

}

void StartExtraCars()
{
    CloseHandle(CreateThread(nullptr, 0, Run, nullptr, 0, nullptr));
}
