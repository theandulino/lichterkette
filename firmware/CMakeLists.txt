cmake_minimum_required(VERSION 3.16)

set(PROJECT_VER "0.2.0")

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
# Andere Chips (Entwicklungsboards, idf.ps1 mit LK_TARGET) bekommen eine eigene Lock-Datei im Build-Ordner
if(DEFINED LK_DEPENDENCIES_LOCK)
    idf_build_set_property(DEPENDENCIES_LOCK "${LK_DEPENDENCIES_LOCK}")
endif()
project(lichterkette)
