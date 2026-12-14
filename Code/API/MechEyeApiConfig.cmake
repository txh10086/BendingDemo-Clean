# Config file for the MechEyeApi package It defines the following variables
# MECHEYEAPI_INCLUDE_DIRS - include directories for MechEyeApi
# MECHEYEAPI_LIBRARY_DIRS - libraries to link against MECHEYEAPI_LIBRARIES - dll
# libraries MECHEYEAPI_FOUND

# Set policies
if(POLICY CMP0054)
  cmake_policy(SET CMP0054 NEW)
endif()

# Compute paths
get_filename_component(MechEyeApiConfig_PATH "${CMAKE_CURRENT_LIST_FILE}" PATH)
if("${CMAKE_CXX_COMPILER_ID}" STREQUAL "MSVC")
  set(MEA_COMPILER_PLATFORM "msvc")
  if(MSVC_TOOLSET_VERSION GREATER_EQUAL 140)
    set(MEA_COMPILER_VERSION "msvc14")
  elseif(MSVC_TOOLSET_VERSION EQUAL 120)
    set(MEA_COMPILER_VERSION "msvc12")
  endif()
elseif("${CMAKE_CXX_COMPILER_ID}" STREQUAL "GNU")
  set(MEA_COMPILER_PLATFORM "gcc")
  set(MEA_COMPILER_VERSION "gcc${CMAKE_CXX_COMPILER_VERSION}")
endif()

if("${MEA_COMPILER_PLATFORM}" STREQUAL "")
  message(FATAL_ERROR "Platform is not supported!")
endif()

if("${MEA_COMPILER_VERSION}" STREQUAL "")
  message(FATAL_ERROR "Compiler is not supported!")
endif()

set(MECHEYEAPI_LIB_RELEASE_PER_COMPILER "${MechEyeApiConfig_PATH}/lib/")
set(MECHEYEAPI_LIB_DEBUG_PER_COMPILER "${MechEyeApiConfig_PATH}/lib_debug/")

set(MECHEYEAPI_LIB_RELEASE "${MECHEYEAPI_LIB_RELEASE_PER_COMPILER}")
set(MECHEYEAPI_LIB_DEBUG "${MECHEYEAPI_LIB_DEBUG_PER_COMPILER}")

list(APPEND MECHEYEAPI_LIBRARY_DIRS optimized "${MECHEYEAPI_LIB_RELEASE}" debug
     "${MECHEYEAPI_LIB_DEBUG}")

if(MSVC)
  set(MECHEYEAPI_DLL_RELEASE "${MECHEYEAPI_DLL_RELEASE_PER_COMPILER}")
  set(MECHEYEAPI_DLL_DEBUG "${MECHEYEAPI_DLL_DEBUG_PER_COMPILER}")
endif()

set(MECHEYEAPI_INCLUDE_DIRS "${MechEyeApiConfig_PATH}/include")

list(APPEND MECHEYEAPI_LIBRARIES optimized "MechEyeApi" debug "MechEyeApid")


set(MECHEYEAPI_FOUND
    TRUE
    CACHE BOOL "" FORCE)
