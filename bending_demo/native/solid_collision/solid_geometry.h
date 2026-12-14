#pragma once
// Shared by the Python geometry adapter and the OMPL motion validator.
// FCL 0.7.0 supplies primitive/triangle collision and OBBRSS BVH distance queries.
#include <array>
#include <memory>
#include <nlohmann/json.hpp>

namespace bending_geometry {
using Point = std::array<double, 3>;
class Solid {
public:
    explicit Solid(const nlohmann::json& specification);
    ~Solid();
    Solid(const Solid&) = delete;
    Solid& operator=(const Solid&) = delete;
    double segmentDistance(const Point& a, const Point& b) const;
    double distance(const Solid& other) const;
private:
    struct Data;
    std::unique_ptr<Data> data;
};
}
