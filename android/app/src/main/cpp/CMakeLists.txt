cmake_minimum_required(VERSION 3.22)
project(hear CXX C)
set(CMAKE_CXX_STANDARD 17)
set(BUILD_SHARED_LIBS OFF)
set(GGML_NATIVE OFF)
set(GGML_OPENMP OFF)
set(GGML_CPU_ARM_ARCH "armv8.2-a+dotprod+fp16+i8mm")  # what the phone's processor has
set(WHISPER_BUILD_TESTS OFF)
set(WHISPER_BUILD_EXAMPLES OFF)
set(WHISPER_BUILD_SERVER OFF)
include(FetchContent)
FetchContent_Declare(whisper GIT_REPOSITORY https://github.com/ggml-org/whisper.cpp.git GIT_TAG 96ec4d9823e9d0211944172da35f9f29134af990  # v1.9.6
    PATCH_COMMAND git checkout -- . COMMAND git apply ${CMAKE_CURRENT_SOURCE_DIR}/whisper.patch)  # to not listen to the start twice, and be told as it goes
FetchContent_MakeAvailable(whisper)
add_library(hear SHARED hear.cpp)
target_link_libraries(hear whisper)
