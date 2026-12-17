// Extra characters for OutRun 2006: Coast 2 Coast.
//
// The game loads each driver's model from a table of file paths. An extra character borrows
// one of the six drivers as its skeleton: while it is picked, that driver's table entry
// points at the character's own model file.
//
// Characters are listed in extra_characters.ini and picked in the licence screen's driver
// menu (see licence_menu.cpp).

#include <mutex>
#include <atomic>
#include <cstdio>

#include "extra_characters.h"

namespace {

constexpr uintptr_t ModelPathTableRva = 0x233558;   // const char* per model set number
constexpr uintptr_t ChosenDriverRva = 0x3C2400;     // the licence's driver, 0 to 5
constexpr DWORD PollMilliseconds = 50;

constexpr Driver Drivers[LicenceSlotCount] = {
    { "dr_mh00", 197, 0 },  // Alberto
    { "dr_s00", 492, 1 },   // Sam
    { "dr_w00", 491, 2 },   // Wolf
    { "dr_gh00", 199, 3 },  // Clarissa
    { "dr_lh00", 198, 4 },  // Jennifer
    { "dr_h00", 493, 5 },   // Holly
};

std::vector<ExtraCharacter> characters;
std::atomic<int> picked{ NobodyPicked };
const char* originalPaths[LicenceSlotCount];
std::string emptyPaths[LicenceSlotCount];   // the drivers with nothing to draw, for cars that hide them

std::string PickFile()
{
    return GameFolder() + "\\extra_characters_picked.ini";
}

const char** ModelPathEntry(const Driver& driver)
{
    return reinterpret_cast<const char**>(GameAddress(ModelPathTableRva)) + driver.modelSet;
}

DWORD ProgramSize()
{
    const auto base = GameAddress(0);
    const auto dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
    return reinterpret_cast<const IMAGE_NT_HEADERS*>(base + dos->e_lfanew)->OptionalHeader.SizeOfImage;
}

// Guards against patching a different build of the game
bool ModelPathTableIsWhereExpected()
{
    if (ProgramSize() <= ChosenDriverRva)
        return false;
    for (int i = 0; i < LicenceSlotCount; i++) {
        originalPaths[i] = *ModelPathEntry(Drivers[i]);
        const std::string expected = std::string("\\CHR\\obj_chr_") + Drivers[i].name + "_pmt.sz";
        if (IsBadStringPtrA(originalPaths[i], MAX_PATH) || _stricmp(originalPaths[i], expected.c_str()) != 0)
            return false;
    }
    return true;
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

std::string ReadImage(const char* section, const char* key, const std::string& ini)
{
    const std::string path = ReadSetting(section, key, ini);
    if (GameFileExists(path))
        return path;
    Log("'%s' has no %s; the menu keeps the borrowed driver's", section, key);
    return "";
}

void LoadCharacters()
{
    const std::string ini = GameFolder() + "\\extra_characters.ini";
    char sections[4096];
    GetPrivateProfileSectionNamesA(sections, sizeof sections, ini.c_str());

    for (const char* section = sections; *section; section += strlen(section) + 1) {
        const std::string base = ReadSetting(section, "base", ini);
        const std::string model = ReadSetting(section, "model", ini);
        const Driver* driver = nullptr;
        for (const Driver& candidate : Drivers)
            if (base == candidate.name)
                driver = &candidate;

        if (driver && GameFileExists(model)) {
            const LicenceImages images = {
                ReadImage(section, "thumbnail", ini),
                ReadImage(section, "name_image", ini),
            };
            characters.push_back({ section, driver, "\\" + model, images });
            Log("character '%s': %s wearing %s", section, driver->name, model.c_str());
        } else {
            Log("skipped '%s': unknown base '%s' or missing model '%s'", section, base.c_str(), model.c_str());
        }
    }
}

void RestorePick()
{
    const std::string name = ReadSetting("picker", "picked", PickFile());
    for (size_t i = 0; i < characters.size(); i++)
        if (characters[i].name == name)
            picked = static_cast<int>(i);
}

void PointDriversAtPickedModel()
{
    const int index = picked;
    const bool hideDrivers = DriverIsHiddenInChosenCar();
    for (int i = 0; i < LicenceSlotCount; i++) {
        const bool replaced = index != NobodyPicked && characters[index].base == &Drivers[i] &&
                              ChosenLicenceSlot() == Drivers[i].licenceSlot;
        const char* wanted = replaced ? characters[index].model.c_str() : originalPaths[i];
        if (hideDrivers && GameFileExists(emptyPaths[i]))
            wanted = emptyPaths[i].c_str();
        if (*ModelPathEntry(Drivers[i]) != wanted) {
            *ModelPathEntry(Drivers[i]) = wanted;
            Log("%s now loads %s", Drivers[i].name, wanted);
        }
    }
}

DWORD WINAPI Run(void*)
{
    if (!ModelPathTableIsWhereExpected()) {
        Log("this is not the expected build of the game; nothing changed");
        return 0;
    }
    for (int i = 0; i < LicenceSlotCount; i++)
        emptyPaths[i] = std::string("\\hidden_drivers\\") + Drivers[i].name + ".sz";
    LoadCharacters();
    LoadHiddenDriverCars();
    if (characters.empty() && !HasHiddenDriverCars())
        return 0;
    RestorePick();
    if (!characters.empty() && !InstallLicenceMenu()) {
        Log("the licence screen is not the expected one; nothing changed");
        return 0;
    }

    for (;; Sleep(PollMilliseconds))
        PointDriversAtPickedModel();
}

}

const std::string& GameFolder()
{
    static const std::string folder = [] {
        char path[MAX_PATH];
        GetModuleFileNameA(nullptr, path, sizeof path);
        const std::string program = path;
        return program.substr(0, program.find_last_of('\\'));
    }();
    return folder;
}

void Log(const char* format, ...)
{
    static std::mutex oneWriterAtATime;
    std::lock_guard<std::mutex> lock(oneWriterAtATime);
    FILE* file = nullptr;
    if (fopen_s(&file, (GameFolder() + "\\extra_characters.log").c_str(), "a") != 0)
        return;
    va_list arguments;
    va_start(arguments, format);
    vfprintf(file, format, arguments);
    va_end(arguments);
    fputc('\n', file);
    fclose(file);
}

uint8_t* GameAddress(uintptr_t rva)
{
    return reinterpret_cast<uint8_t*>(GetModuleHandleA(nullptr)) + rva;
}

const std::vector<ExtraCharacter>& ExtraCharacters()
{
    return characters;
}

int PickedCharacter()
{
    return picked;
}

void PickCharacter(int index)
{
    picked = index;
    const char* name = index == NobodyPicked ? "" : characters[index].name.c_str();
    WritePrivateProfileStringA("picker", "picked", name, PickFile().c_str());
    Log("picked %s", *name ? name : "none of the extra characters");
}

int ChosenLicenceSlot()
{
    return *reinterpret_cast<const int*>(GameAddress(ChosenDriverRva));
}

void StartExtraCharacters()
{
    DeleteFileA((GameFolder() + "\\extra_characters.log").c_str());
    CloseHandle(CreateThread(nullptr, 0, Run, nullptr, 0, nullptr));
}
