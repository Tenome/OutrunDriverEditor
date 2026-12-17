#pragma once

#include <windows.h>
#include <cstdint>
#include <string>
#include <vector>

constexpr int LicenceSlotCount = 6;     // the drivers the licence menu offers
constexpr int NobodyPicked = -1;

struct Driver {
    const char* name;
    int modelSet;
    int licenceSlot;
};

// Images for the licence menu, stored upside down like the game's own sheets.
// Any size with the right proportions works. An empty path keeps the image of the
// driver the character borrows.
struct LicenceImages {
    std::string thumbnail;      // 66 x 75 in the unmodified game
    std::string nameImage;      // 179 x 16 in the unmodified game
};

struct ExtraCharacter {
    std::string name;
    const Driver* base;
    std::string model;          // relative to the game folder, starting with a backslash
    LicenceImages images;
};

const std::string& GameFolder();
void Log(const char* format, ...);
uint8_t* GameAddress(uintptr_t rva);
const std::vector<ExtraCharacter>& ExtraCharacters();
int PickedCharacter();          // index into ExtraCharacters(), or NobodyPicked
void PickCharacter(int index);
int ChosenLicenceSlot();

void LoadHiddenDriverCars();
bool HasHiddenDriverCars();
bool DriverIsHiddenInChosenCar();   // the car the player confirmed has its driver hidden

void StartExtraCharacters();
bool InstallLicenceMenu();
