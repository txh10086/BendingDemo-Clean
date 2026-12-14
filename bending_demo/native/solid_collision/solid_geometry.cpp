#include "solid_geometry.h"
#include <fcl/fcl.h>
#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

namespace bending_geometry {
using V = fcl::Vector3d;
using Transform = fcl::Transform3d;
using Geometry = fcl::CollisionGeometryd;
using Mesh = fcl::BVHModel<fcl::OBBRSSd>;
using json = nlohmann::json;
constexpr double EPS = 1e-8;
constexpr double PROBE_RADIUS = 1e-7;

static V vector(const json& j) {
    if (!j.is_array() || j.size() != 3) throw std::invalid_argument("Expected a 3D point");
    V p(j[0].get<double>(), j[1].get<double>(), j[2].get<double>());
    if (!p.allFinite()) throw std::invalid_argument("Non-finite geometry coordinate");
    return p;
}
static V vector(const Point& p) { return V(p[0], p[1], p[2]); }
static Transform placement(const V& a, const V& b) {
    Transform t = Transform::Identity();
    t.translation() = (a + b) * .5;
    if ((b-a).norm() > EPS)
        t.linear() = Eigen::Quaterniond::FromTwoVectors(V::UnitZ(), b-a).toRotationMatrix();
    return t;
}
static double positive(const json& j, const char* key) {
    double x=j.at(key).get<double>();
    if (!std::isfinite(x) || x <= 0) throw std::invalid_argument("Invalid positive shape dimension");
    return x;
}

struct Part {
    std::shared_ptr<Geometry> shape;
    Transform transform = Transform::Identity();
    double padding = 0;
    // Meshes describe closed solids. FCL alone tests their boundary; winding
    // classification also rejects a pipe wholly inside a closed mesh.
    std::vector<V> vertices;
    std::vector<fcl::Triangle> triangles;
    std::vector<V> component_samples;
    V lo, hi;
    bool contains(const V& p) const {
        if (vertices.empty() || (p.array()<lo.array()-EPS).any() || (p.array()>hi.array()+EPS).any()) return false;
        // Oriented solid-angle winding number (Van Oosterom & Strackee, 1983).
        // Summation uses long double; topology/orientation is checked at import.
        long double angle=0;
        for (const auto& tri:triangles) {
            const V a=vertices[tri[0]]-p, b=vertices[tri[1]]-p, c=vertices[tri[2]]-p;
            const long double la=a.norm(),lb=b.norm(),lc=c.norm();
            if (std::min({la,lb,lc}) < EPS) return true;
            const long double numerator=a.dot(b.cross(c));
            const long double denominator=la*lb*lc+static_cast<long double>(a.dot(b))*lc+
                static_cast<long double>(b.dot(c))*la+static_cast<long double>(c.dot(a))*lb;
            angle += 2*std::atan2(numerator,denominator);
        }
        return std::abs(angle) > 2*std::acos(-1.0L);
    }
    bool containsAny(const Part& other) const {
        if(vertices.empty())return false;
        if(other.vertices.empty())return contains(other.transform.translation());
        for(const auto& p:other.component_samples)if(contains(p))return true;
        return false;
    }
};
struct Solid::Data {
    std::vector<Part> parts;
    // Point-cloud occupancy uses the same FCL box distance, with FCL's tree
    // broad phase. Existing authored solids keep their original query path.
    std::vector<std::unique_ptr<fcl::CollisionObjectd>> objects;
    std::unique_ptr<fcl::DynamicAABBTreeCollisionManagerd> voxel_tree;
};

static bool selfIntersects(const Mesh& mesh,const Part& p) {
    // Traverse pairs of FCL BVH nodes once. Adjacent triangles legitimately
    // meet at their shared indexed boundary; disjoint faces must not intersect.
    std::vector<std::pair<int,int>> stack{{0,0}};
    while(!stack.empty()) {
        auto indices=stack.back();stack.pop_back();
        const auto& a=mesh.getBV(indices.first);const auto& b=mesh.getBV(indices.second);
        if(indices.first==indices.second) {
            if(!a.isLeaf()) {
                stack.emplace_back(a.leftChild(),a.leftChild());
                stack.emplace_back(a.leftChild(),a.rightChild());
                stack.emplace_back(a.rightChild(),a.rightChild());
            }
        } else if(a.bv.overlap(b.bv)) {
            if(a.isLeaf() && b.isLeaf()) {
                const auto& ta=p.triangles[a.primitiveId()];const auto& tb=p.triangles[b.primitiveId()];
                bool adjacent=false;
                for(int i=0;i<3;i++)for(int j=0;j<3;j++)if(ta[i]==tb[j])adjacent=true;
                if(!adjacent && fcl::detail::Intersect<double>::intersect_Triangle(
                    p.vertices[ta[0]],p.vertices[ta[1]],p.vertices[ta[2]],
                    p.vertices[tb[0]],p.vertices[tb[1]],p.vertices[tb[2]]))return true;
            } else if(!a.isLeaf() && (b.isLeaf() || a.num_primitives>b.num_primitives)) {
                stack.emplace_back(a.leftChild(),indices.second);stack.emplace_back(a.rightChild(),indices.second);
            } else {
                stack.emplace_back(indices.first,b.leftChild());stack.emplace_back(indices.first,b.rightChild());
            }
        }
    }
    return false;
}

static void parse(const json& j, std::vector<Part>& parts, double inherited=0, unsigned depth=0) {
    if (depth>4 || parts.size()>16384) throw std::invalid_argument("Geometry complexity limit");
    std::string type=j.at("type").get<std::string>();
    double padding=j.value("error_mm",0.0)+inherited;
    if (!std::isfinite(padding) || padding<0 || padding>1000) throw std::invalid_argument("Invalid geometry error bound");
    if (type=="voxel_grid") {
        if(depth!=0)throw std::invalid_argument("Voxel grid must be a root geometry");
        const V origin=vector(j.at("origin"));const double size=positive(j,"size");
        const auto& cells=j.at("cells");
        if(!cells.is_array() || cells.empty() || cells.size()>200000)
            throw std::invalid_argument("Voxel occupancy complexity limit");
        // Expand the full occupied cube in all axes, never replace it by a
        // centroid. error_mm here is an explicitly conservative box margin.
        auto shape=std::make_shared<fcl::Boxd>(size+2*padding,size+2*padding,size+2*padding);
        shape->computeLocalAABB();parts.reserve(cells.size());
        for(const auto& cell:cells) {
            if(!cell.is_array() || cell.size()!=3 || !cell[0].is_number_integer() ||
               !cell[1].is_number_integer() || !cell[2].is_number_integer())
                throw std::invalid_argument("Voxel indices must be integers");
            Part p;p.shape=shape;p.transform.translation()=origin+(vector(cell)+V::Constant(.5))*size;
            parts.push_back(std::move(p));
        }
        return;
    }
    if (type=="compound") {
        const auto& children=j.at("children");
        if (!children.is_array() || children.empty()) throw std::invalid_argument("Empty compound geometry");
        for(const auto& child:children)parse(child,parts,padding,depth+1);
        return;
    }
    Part p;p.padding=padding;
    if (type=="box") {
        V lo=vector(j.at("min")),hi=vector(j.at("max"));
        if ((hi.array()<=lo.array()).any()) throw std::invalid_argument("Invalid box extents");
        p.shape=std::make_shared<fcl::Boxd>(hi-lo);p.transform.translation()=(lo+hi)*.5;
    } else if (type=="cylinder" || type=="capsule") {
        V a=vector(j.at("a")),b=vector(j.at("b"));double r=positive(j,"radius");
        if ((b-a).norm()<=EPS && type=="cylinder") throw std::invalid_argument("Zero-length cylinder");
        p.transform=placement(a,b);
        if(type=="cylinder")p.shape=std::make_shared<fcl::Cylinderd>(r,(b-a).norm());
        else p.shape=std::make_shared<fcl::Capsuled>(r,(b-a).norm());
    } else if (type=="sphere") {
        p.shape=std::make_shared<fcl::Sphered>(positive(j,"radius"));p.transform.translation()=vector(j.at("center"));
    } else if (type=="mesh") {
        if (j.at("vertices").size()>100000 || j.at("triangles").size()>200000)
            throw std::invalid_argument("Mesh complexity limit");
        for(const auto& v:j.at("vertices"))p.vertices.push_back(vector(v));
        for(const auto& tri:j.at("triangles")) {
            if (!tri.is_array() || tri.size()!=3)throw std::invalid_argument("Invalid triangle");
            int a=tri[0].get<int>(),b=tri[1].get<int>(),c=tri[2].get<int>();
            if(std::min({a,b,c})<0 || std::max({a,b,c})>=int(p.vertices.size()))throw std::invalid_argument("Triangle index out of range");
            p.triangles.emplace_back(a,b,c);
        }
        if(p.vertices.size()<4 || p.triangles.size()<4)throw std::invalid_argument("Empty mesh");
        auto mesh=std::make_shared<Mesh>();
        if(mesh->beginModel(int(p.triangles.size()),int(p.vertices.size()))!=fcl::BVH_OK ||
           mesh->addSubModel(p.vertices,p.triangles)!=fcl::BVH_OK || mesh->endModel()!=fcl::BVH_OK)
            throw std::runtime_error("FCL BVH construction failed");
        if(selfIntersects(*mesh,p))throw std::invalid_argument("self-intersecting mesh");
        p.shape=mesh;p.lo=p.hi=p.vertices.front();
        for(const auto& v:p.vertices){p.lo=p.lo.cwiseMin(v);p.hi=p.hi.cwiseMax(v);}
        // One vertex from every connected shell is needed for mesh/mesh
        // containment. A single global vertex misses a detached inner shell.
        std::vector<int> parents(p.vertices.size());std::iota(parents.begin(),parents.end(),0);
        auto root=[&parents](int x){while(parents[x]!=x){parents[x]=parents[parents[x]];x=parents[x];}return x;};
        for(const auto& tri:p.triangles) {
            parents[root(tri[1])]=root(tri[0]);parents[root(tri[2])]=root(tri[0]);
        }
        std::set<int> sampled;
        for(const auto& tri:p.triangles)if(sampled.insert(root(tri[0])).second)
            p.component_samples.push_back(p.vertices[tri[0]]);
    } else throw std::invalid_argument("Unsupported collision geometry type: "+type);
    p.shape->computeLocalAABB();parts.push_back(std::move(p));
}

Solid::Solid(const json& j):data(std::make_unique<Data>()){
    parse(j,data->parts);
    if(j.at("type")=="voxel_grid") {
        data->voxel_tree=std::make_unique<fcl::DynamicAABBTreeCollisionManagerd>();
        std::vector<fcl::CollisionObjectd*> raw;raw.reserve(data->parts.size());
        for(auto& part:data->parts) {
            auto obj=std::make_unique<fcl::CollisionObjectd>(part.shape,part.transform);
            obj->setUserData(&part);raw.push_back(obj.get());data->objects.push_back(std::move(obj));
        }
        data->voxel_tree->registerObjects(raw);data->voxel_tree->setup();
    }
}
Solid::~Solid()=default;
static double separation(const Geometry* a,const Transform& ta,const Geometry* b,const Transform& tb) {
    // A fresh request/result is local to each query; immutable BVHs are shared.
    fcl::DistanceRequestd request(false,false,0.0,0.0,1e-9,fcl::GST_LIBCCD);
    fcl::DistanceResultd result;
    const double distance=fcl::distance(a,ta,b,tb,request,result);
    if(!std::isfinite(distance) || distance==std::numeric_limits<double>::max())
        throw std::runtime_error("FCL did not produce a finite distance");
    return std::max(0.0,distance);
}
struct VoxelQuery { double best=std::numeric_limits<double>::infinity(); };
static bool voxelDistance(fcl::CollisionObjectd* a,fcl::CollisionObjectd* b,void* opaque,double& distance) {
    auto& query=*static_cast<VoxelQuery*>(opaque);
    const auto* pa=static_cast<Part*>(a->getUserData());
    const auto* pb=static_cast<Part*>(b->getUserData());
    if(pa && pb && (pa->containsAny(*pb) || pb->containsAny(*pa)))query.best=0;
    else query.best=std::min(query.best,separation(a->collisionGeometry().get(),a->getTransform(),
                                                b->collisionGeometry().get(),b->getTransform()));
    distance=query.best;return query.best<=EPS;
}
double Solid::segmentDistance(const Point& ap,const Point& bp) const {
    const V a=vector(ap),b=vector(bp);const double length=(b-a).norm();
    // A tiny, explicit probe radius avoids degenerate GJK support maps. Adding
    // it back recovers centerline distance outside; contacts remain conservative.
    fcl::Capsuled probe(PROBE_RADIUS,length);Transform t=placement(a,b);
    if(data->voxel_tree) {
        auto shape=std::make_shared<fcl::Capsuled>(PROBE_RADIUS,length);
        fcl::CollisionObjectd object(shape,t);object.setUserData(nullptr);VoxelQuery query;
        data->voxel_tree->distance(&object,&query,voxelDistance);
        return query.best>0?query.best+PROBE_RADIUS:0;
    }
    double best=std::numeric_limits<double>::infinity();
    for(const auto& p:data->parts) {
        if(p.contains(a) || p.contains(b))return 0;
        double d=separation(&probe,t,p.shape.get(),p.transform);
        if(d>0)d+=PROBE_RADIUS;
        best=std::min(best,std::max(0.0,d-p.padding));
        if(best<=EPS)return 0;
    }
    return best;
}
double Solid::distance(const Solid& other) const {
    if(!data->voxel_tree && other.data->voxel_tree)return other.distance(*this);
    if(data->voxel_tree) {
        if(other.data->voxel_tree) {
            VoxelQuery query;data->voxel_tree->distance(other.data->voxel_tree.get(),&query,voxelDistance);
            return query.best;
        }
        double best=std::numeric_limits<double>::infinity();
        for(const auto& part:other.data->parts) {
            fcl::CollisionObjectd object(part.shape,part.transform);
            object.setUserData(const_cast<Part*>(&part));VoxelQuery query;
            // Tree pruning uses the unpadded distance. Subtract the query
            // solid's margin only afterwards, so it cannot prune a closer box.
            data->voxel_tree->distance(&object,&query,voxelDistance);
            best=std::min(best,std::max(0.,query.best-part.padding));
            if(best<=EPS)return 0;
        }
        return best;
    }
    double best=std::numeric_limits<double>::infinity();
    for(const auto& a:data->parts)for(const auto& b:other.data->parts) {
        if(a.containsAny(b) || b.containsAny(a))return 0;
        const double d=separation(a.shape.get(),a.transform,b.shape.get(),b.transform);
        best=std::min(best,std::max(0.0,d-a.padding-b.padding));
        if(best<=EPS)return 0;
    }
    return best;
}
}
