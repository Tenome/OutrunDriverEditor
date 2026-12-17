// Hides the driver in chosen cars.
//
// hidden_drivers.ini lists the cars, by the name in their file names (Cars\obj_plcar_<name>_pmt.sz):
//   [cars]
//   dino=1
// For those cars, and their tuned versions, the driver's model path points at an emptied copy of the
// driver (hidden_drivers\<driver>.sz), so the game draws nothing. The game keeps the number of the car
// the player confirmed in the car select screen; the path is switched while that car is chosen.

#include <set>
#include <string>

#include "extra_characters.h"

namespace {

constexpr uintptr_t ModelPathTableRva = 0x233558;   // const char* per model set number
constexpr uintptr_t ModelSetOfCarRva = 0x1B2FE0;    // per car, 8 bytes each, starting with its model set
constexpr uintptr_t ChosenCarRva = 0x255B59;        // the car confirmed in the car select screen
constexpr int CarCount = 30;

std::set<std::string> hiddenCars;

// "\CARS\obj_plcar_dino_t_pmt.sz" -> "dino"
std::string CarNameOf(int car)
{
    const int modelSet = reinterpret_cast<const int*>(GameAddress(ModelSetOfCarRva))[car * 2];
    const char* path = reinterpret_cast<const char* const*>(GameAddress(ModelPathTableRva))[modelSet];
    if (IsBadStringPtrA(path, MAX_PATH))
        return "";
    std::string name = path;
    const std::string start = "obj_plcar_", end = "_pmt.sz";
    const size_t from = name.find(start), to = name.rfind(end);
    if (from == std::string::npos || to == std::string::npos || to < from + start.size())
        return "";
    name = name.substr(from + start.size(), to - from - start.size());
    if (name.size() > 2 && name.compare(name.size() - 2, 2, "_t") == 0)
        name.resize(name.size() - 2);
    return name;
}

}

void LoadHiddenDriverCars()
{
    char keys[4096];
    const std::string ini = GameFolder() + "\\hidden_drivers.ini";
    GetPrivateProfileStringA("cars", nullptr, "", keys, sizeof keys, ini.c_str());
    for (const char* key = keys; *key; key += strlen(key) + 1) {
        if (GetPrivateProfileIntA("cars", key, 0, ini.c_str()) != 0) {
            hiddenCars.insert(key);
            Log("the driver is hidden in %s", key);
        }
    }
}

bool HasHiddenDriverCars()
{
    return !hiddenCars.empty();
}

bool DriverIsHiddenInChosenCar()
{
    static int lastCar = -1;
    const int car = *GameAddress(ChosenCarRva);
    if (car >= CarCount)
        return false;
    const std::string name = CarNameOf(car);
    if (car != lastCar) {
        lastCar = car;
        Log("chosen car %d is %s", car, name.c_str());
    }
    return hiddenCars.count(name) != 0;
}
