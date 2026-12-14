// Experiment only. Match planner.py/collision.py arithmetic and predicates.
#include <algorithm>
#include <cmath>

#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif

namespace {
constexpr double EPS = 1e-8;

double dot(const double* a, const double* b) {
    // CPython 3.12's float sum uses compensated addition. A naive three-term
    // reduction can change the near-parallel branch or a tangency decision.
    double sum = 0., correction = 0.;
    for (int k = 0; k < 3; ++k) {
        const double term = a[k] * b[k];
        const double next = sum + term;
        correction += std::abs(sum) >= std::abs(term)
            ? (sum - next) + term : (term - next) + sum;
        sum = next;
    }
    return correction != 0. && std::isfinite(correction) ? sum + correction : sum;
}

double distance(const double* a, const double* b) {
    double delta[3];
    for (int k = 0; k < 3; ++k) delta[k] = a[k] - b[k];
    return std::sqrt(dot(delta, delta));
}

void point_at(const double* a, const double* delta, double t, double* out) {
    for (int k = 0; k < 3; ++k) out[k] = a[k] + delta[k] * t;
}

double clamp01(double value) {
    return std::max(0., std::min(1., value));
}

double segment_distance(const double* a, const double* b,
                        const double* c, const double* d) {
    double u[3], v[3], w[3];
    for (int k = 0; k < 3; ++k) {
        u[k] = b[k] - a[k];
        v[k] = d[k] - c[k];
        w[k] = a[k] - c[k];
    }
    const double aa = dot(u, u), bb = dot(u, v), cc = dot(v, v);
    const double dd = dot(u, w), ee = dot(v, w);
    double left[3], right[3];
    if (aa < EPS && cc < EPS) return distance(a, c);
    if (aa < EPS) {
        point_at(c, v, clamp01(ee / cc), right);
        return distance(a, right);
    }
    if (cc < EPS) {
        point_at(a, u, clamp01(-dd / aa), left);
        return distance(left, c);
    }
    const double den = aa * cc - bb * bb;
    double ss = den > EPS ? clamp01((bb * ee - cc * dd) / den) : 0.;
    double tt = (bb * ss + ee) / cc;
    if (tt < 0.) {
        tt = 0.;
        ss = clamp01(-dd / aa);
    } else if (tt > 1.) {
        tt = 1.;
        ss = clamp01((bb - dd) / aa);
    }
    // Keep the two point constructions before subtraction, matching Python.
    // w + ss*u - tt*v would be algebraically equal but round differently.
    point_at(a, u, ss, left);
    point_at(c, v, tt, right);
    return distance(left, right);
}

bool hits_box(const double* a, const double* b, const double* box) {
    double low = 0., high = 1.;
    for (int k = 0; k < 3; ++k) {
        const double v = b[k] - a[k];
        if (std::abs(v) < EPS) {
            if (a[k] < box[k] || a[k] > box[3 + k]) return false;
        } else {
            const double t1 = (box[k] - a[k]) / v;
            const double t2 = (box[3 + k] - a[k]) / v;
            low = std::max(low, std::min(t1, t2));
            high = std::min(high, std::max(t1, t2));
            if (low > high) return false;
        }
    }
    return true;
}
}

API int graph_collision_abi() { return 1; }

API double graph_segment_distance_check(const double* points) {
    return segment_distance(points, points + 3, points + 6, points + 9);
}

// Six doubles per box; thirteen per capsule: a,b,radius,min,max.
// Return -1 for clear, otherwise the first original-order blocker index.
API int graph_segment_blocker(const double* boxes, int box_count,
                              const double* capsules, int capsule_count,
                              double ax, double ay, double az,
                              double bx, double by, double bz) {
    const double a[3] = {ax, ay, az}, b[3] = {bx, by, bz};
    for (int i = 0; i < box_count; ++i) {
        if (hits_box(a, b, boxes + 6 * i)) return i;
    }
    double lo[3], hi[3];
    for (int k = 0; k < 3; ++k) {
        lo[k] = std::min(a[k], b[k]);
        hi[k] = std::max(a[k], b[k]);
    }
    for (int i = 0; i < capsule_count; ++i) {
        const double* c = capsules + 13 * i;
        if (lo[0] > c[10] + EPS || c[7] > hi[0] + EPS ||
            lo[1] > c[11] + EPS || c[8] > hi[1] + EPS ||
            lo[2] > c[12] + EPS || c[9] > hi[2] + EPS) continue;
        if (segment_distance(a, b, c, c + 3) <= c[6] + EPS)
            return box_count + i;
    }
    return -1;
}
