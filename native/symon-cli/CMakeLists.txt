cmake_minimum_required(VERSION 3.20)
project(symon-cli VERSION 0.5.0 LANGUAGES CXX)

if(NOT WIN32)
    message(FATAL_ERROR "The Studio health target requires the Windows SDK (WinHTTP).")
endif()

add_executable(symon
    src/main.cpp
    src/app.cpp
    src/command/health.cpp
    src/http/winhttp_health.cpp
    src/parser/parser.cpp
    src/output/output.cpp
)
target_compile_features(symon PRIVATE cxx_std_20)
target_include_directories(symon PRIVATE include)
target_compile_definitions(symon PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
target_link_libraries(symon PRIVATE winhttp)
if(MSVC)
    target_compile_definitions(symon PRIVATE _CRT_SECURE_NO_WARNINGS)
    target_compile_options(symon PRIVATE /W4 /permissive-)
else()
    target_compile_options(symon PRIVATE -Wall -Wextra -Wpedantic)
endif()
