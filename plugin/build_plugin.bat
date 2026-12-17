@echo off
rem Makes plugin\build\dsound.dll. Run from an "x86 Native Tools Command Prompt for VS".
cd /d "%~dp0"
if not exist build mkdir build
cl /nologo /LD /MT /O2 /EHsc /std:c++17 /W3 /Fobuild\ /Febuild\dsound.dll dsound_proxy.cpp extra_characters.cpp hidden_drivers.cpp licence_menu.cpp licence_art.cpp user32.lib /link /DEF:dsound.def
