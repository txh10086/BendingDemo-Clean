#include "solid_geometry.h"
#include <limits>
#include <string>
#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C"
#endif
using bending_geometry::Solid;
static thread_local std::string last_error;
API int solid_geometry_abi(){return 1;}
API const char* solid_geometry_error(){return last_error.c_str();}
API void* solid_geometry_create(const char* json) {
    try {last_error.clear();return new Solid(nlohmann::json::parse(json));}
    catch(const std::exception& e){last_error=e.what();return nullptr;}
}
API void solid_geometry_destroy(void* p){delete static_cast<Solid*>(p);}
API double solid_segment_distance(void* p,double ax,double ay,double az,double bx,double by,double bz) {
    try {last_error.clear();return static_cast<Solid*>(p)->segmentDistance({ax,ay,az},{bx,by,bz});}
    catch(const std::exception& e){last_error=e.what();return std::numeric_limits<double>::quiet_NaN();}
}
API double solid_pair_distance(void* a,void* b) {
    try {last_error.clear();return static_cast<Solid*>(a)->distance(*static_cast<Solid*>(b));}
    catch(const std::exception& e){last_error=e.what();return std::numeric_limits<double>::quiet_NaN();}
}
API int solid_points_distance(void* p,int n,const double* xyz,double* result) {
    try {
        last_error.clear();
        for(int i=0;i<n;i++)result[i]=static_cast<Solid*>(p)->segmentDistance(
            {xyz[3*i],xyz[3*i+1],xyz[3*i+2]},{xyz[3*i],xyz[3*i+1],xyz[3*i+2]});
        return 0;
    } catch(const std::exception& e){last_error=e.what();return -1;}
}
