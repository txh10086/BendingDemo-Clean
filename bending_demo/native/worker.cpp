// OMPL 2.0.1; AORRTC includes pinned upstream PR 1471 (sources.lock.json).
// Process isolation gives every request its own reproducible RNG and termination budget.
#include <ompl/base/spaces/RealVectorStateSpace.h>
#include <ompl/base/objectives/PathLengthOptimizationObjective.h>
#include <ompl/base/MotionValidator.h>
#include <ompl/geometric/SimpleSetup.h>
#include <ompl/geometric/planners/rrt/RRTConnect.h>
#include <ompl/geometric/planners/rrt/AORRTC.h>
#include <ompl/geometric/planners/rrt/RRTstar.h>
#include <ompl/geometric/planners/rrt/InformedRRTstar.h>
#include <ompl/geometric/planners/informedtrees/BITstar.h>
#include <ompl/geometric/planners/informedtrees/EITstar.h>
#include <ompl/geometric/planners/prm/PRMstar.h>
#include <ompl/geometric/planners/prm/LazyPRMstar.h>
#include <ompl/util/RandomNumbers.h>
#include <ompl/util/Console.h>
#include <nlohmann/json.hpp>
#include "solid_geometry.h"
#include <array>
#include <atomic>
#include <algorithm>
#include <chrono>
#include <iostream>
#include <fstream>
#include <cmath>
#ifdef _WIN32
#include <windows.h>
#endif

namespace ob=ompl::base;
namespace og=ompl::geometric;
using json=nlohmann::json;
using V=std::array<double,3>;
struct Box {
    V lo,hi;
    std::shared_ptr<bending_geometry::Solid> solid;
    double padding=0;
};
struct Capsule { V a,b; double radius; Box bounds; };
static V minus(const V&a,const V&b){return {a[0]-b[0],a[1]-b[1],a[2]-b[2]};}
static double dot3(const V&a,const V&b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
static double segmentDistance(const V&a,const V&b,const V&c,const V&d){
    V u=minus(b,a),v=minus(d,c),w=minus(a,c);
    double aa=dot3(u,u),bb=dot3(u,v),cc=dot3(v,v),dd=dot3(u,w),ee=dot3(v,w),s=0,t=0;
    if(aa<1e-12)t=cc>1e-12?std::clamp(ee/cc,0.,1.):0.;
    else if(cc<1e-12)s=std::clamp(-dd/aa,0.,1.);
    else {double den=aa*cc-bb*bb;s=den>1e-12?std::clamp((bb*ee-cc*dd)/den,0.,1.):0.;
        t=(bb*s+ee)/cc;if(t<0){t=0;s=std::clamp(-dd/aa,0.,1.);}else if(t>1){t=1;s=std::clamp((bb-dd)/aa,0.,1.);}}
    V z={w[0]+s*u[0]-t*v[0],w[1]+s*u[1]-t*v[1],w[2]+s*u[2]-t*v[2]};return std::sqrt(dot3(z,z));
}
static V point(const ob::State *s) {
    const auto *v=s->as<ob::RealVectorStateSpace::StateType>();
    return {v->values[0],v->values[1],v->values[2]};
}
static bool hit(const V&a,const V&b,const Box&o) {
    double lo=0,hi=1;
    for(int k=0;k<3;k++) {
        double d=b[k]-a[k];
        if(std::abs(d)<1e-12) { if(a[k]<o.lo[k]||a[k]>o.hi[k])return false; }
        else { double x=(o.lo[k]-a[k])/d,y=(o.hi[k]-a[k])/d;
            if(x>y)std::swap(x,y); lo=std::max(lo,x);hi=std::min(hi,y);if(lo>hi)return false; }
    }
    return !o.solid || o.solid->segmentDistance(a,b)<=o.padding+1e-8;
}
class ExactBoxes : public ob::MotionValidator {
public:
    std::vector<Box> boxes;
    std::vector<Capsule> capsules;
    mutable std::atomic<unsigned long> calls{0};
    mutable std::atomic<unsigned long> collisionQueries{0};
    mutable std::atomic<long long> collisionNanos{0};
    unsigned long workLimit;
    ExactBoxes(const ob::SpaceInformationPtr&si,std::vector<Box>b,std::vector<Capsule>c,unsigned long limit):MotionValidator(si),boxes(std::move(b)),capsules(std::move(c)),workLimit(limit){}
    bool clear(const V&a,const V&b)const{
        // Charge actual state/segment queries, not how often a planner polls
        // its stop callback. Once exhausted, no new edge can be accepted;
        // already verified incumbent paths remain available for export.
        if(collisionQueries.load(std::memory_order_relaxed)>=workLimit)return false;
        struct Clock {
            std::atomic<long long> &total;std::chrono::steady_clock::time_point start=std::chrono::steady_clock::now();
            ~Clock(){total.fetch_add(std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now()-start).count(),std::memory_order_relaxed);}
        } clock{collisionNanos};
        ++collisionQueries;
        for(const auto&o:boxes)if(hit(a,b,o))return false;
        for(const auto&o:capsules)if(hit(a,b,o.bounds)&&segmentDistance(a,b,o.a,o.b)<=o.radius+1e-8)return false;
        return true;
    }
    bool checkMotion(const ob::State*a,const ob::State*b)const override {
        calls++;
        if(!clear(point(a),point(b))){invalid_++;return false;}
        valid_++;return true;
    }
    bool checkMotion(const ob::State*a,const ob::State*b,std::pair<ob::State*,double>&last)const override {
        if(checkMotion(a,b))return true;
        double lo=0,hi=1; auto *tmp=si_->allocState();
        for(int i=0;i<24;i++){double t=(lo+hi)/2;si_->getStateSpace()->interpolate(a,b,t,tmp);
            bool ok=clear(point(a),point(tmp));
            if(ok)lo=t;else hi=t;
        }
        last.second=lo;if(last.first)si_->getStateSpace()->interpolate(a,b,lo,last.first);
        si_->freeState(tmp);return false;
    }
};
int main(int argc,char **argv) {
#ifdef _WIN32
    SetErrorMode(SEM_FAILCRITICALERRORS|SEM_NOGPFAULTERRORBOX);
#endif
    try {
        json j;
        if(argc==2){std::ifstream input(argv[1]);input>>j;}
        else std::cin>>j;
        const auto started=std::chrono::steady_clock::now();
        auto elapsed=[&](){return std::chrono::duration<double>(std::chrono::steady_clock::now()-started).count();};
        ompl::msg::setLogLevel(ompl::msg::LOG_NONE);
        unsigned seed=j.at("seed");ompl::RNG::setSeed(seed);
        auto space=std::make_shared<ob::RealVectorStateSpace>(3);
        ob::RealVectorBounds bounds(3);for(int k=0;k<3;k++){bounds.setLow(k,j["bounds"][0][k]);bounds.setHigh(k,j["bounds"][1][k]);}space->setBounds(bounds);
        og::SimpleSetup ss(space);auto si=ss.getSpaceInformation();
        std::vector<Box> boxes;unsigned solidCount=0;
        for(auto&o:j["boxes"]){
            Box box{o["min"].get<V>(),o["max"].get<V>()};
            if(o.contains("geometry")){
                box.solid=std::make_shared<bending_geometry::Solid>(o["geometry"]);
                box.padding=o.value("_padding_mm",0.0);++solidCount;
            }
            boxes.push_back(std::move(box));
        }
        std::vector<Capsule> capsules;
        if(j.contains("capsules"))for(auto&o:j["capsules"]){
            Capsule c{o["a"].get<V>(),o["b"].get<V>(),o["radius"].get<double>(),{}};
            for(int k=0;k<3;k++){c.bounds.lo[k]=std::min(c.a[k],c.b[k])-c.radius;c.bounds.hi[k]=std::max(c.a[k],c.b[k])+c.radius;}
            capsules.push_back(c);
        }
        unsigned limit=j.value("max_iterations",4000u);double budget=j.value("time_limit_s",2.0);
        auto motion=std::make_shared<ExactBoxes>(si,boxes,capsules,limit);si->setMotionValidator(motion);
        ss.setStateValidityChecker([&](const ob::State*s){if(!space->satisfiesBounds(s))return false;
            V v=point(s);return motion->clear(v,v);});
        ob::ScopedState<> start(space),goal(space);for(int k=0;k<3;k++){start[k]=j["start"][k];goal[k]=j["end"][k];}
        ss.setStartAndGoalStates(start,goal,1e-7);
        ss.setOptimizationObjective(std::make_shared<ob::PathLengthOptimizationObjective>(si));
        std::string algorithm=j.at("algorithm");ob::PlannerPtr planner;
        const bool diagnostic=j.value("diagnostic",false);
        if(diagnostic)std::cerr<<"create "<<algorithm<<std::endl;
        if(algorithm=="rrt_connect")planner=std::make_shared<og::RRTConnect>(si);
        else if(algorithm=="aorrtc") {
            auto p=std::make_shared<og::AORRTC>(si);
            // AORRTC 2.0.1 exposes setRange directly, not through ParamSet.
            p->setRange(j.value("range_mm",100.0));planner=p;
        }
        else if(algorithm=="rrt_star")planner=std::make_shared<og::RRTstar>(si);
        else if(algorithm=="informed_rrt_star")planner=std::make_shared<og::InformedRRTstar>(si);
        else if(algorithm=="bit_star")planner=std::make_shared<og::BITstar>(si);
        else if(algorithm=="eit_star")planner=std::make_shared<og::EITstar>(si);
        else if(algorithm=="prm_star")planner=std::make_shared<og::PRMstar>(si);
        else if(algorithm=="lazy_prm_star")planner=std::make_shared<og::LazyPRMstar>(si);
        else throw std::runtime_error("unknown OMPL planner");
        if(planner->params().hasParam("range"))planner->params().setParam("range",std::to_string(j.value("range_mm",100.0)));
        ss.setPlanner(planner);ss.setup();
        if(diagnostic)std::cerr<<"setup complete"<<std::endl;
        json paths=json::array();double first=-1;std::string firstObservation="not_observed";
        ss.getProblemDefinition()->setIntermediateSolutionCallback(
          [&](const ob::Planner*,const std::vector<const ob::State*>&states,const ob::Cost&){
            if(first<0){first=elapsed();firstObservation="intermediate_callback";}json p=json::array();for(auto*s:states)p.push_back(point(s));
            if(p.size()>1){paths.push_back(p);if(paths.size()>32)paths.erase(paths.begin());}
          });
        std::atomic<unsigned> checks{0};
        // AORRTC does not publish intermediate callbacks in 2.0.1. Observe its
        // shared ProblemDefinition at termination polls without changing source.
        ob::PlannerTerminationCondition stop([&](){
            // The simplifier may poll while mutating its path. Read only the
            // solution flag here; copy geometry after solve has returned.
            if(algorithm=="aorrtc" && first<0 && ss.haveExactSolutionPath()) {
                first=elapsed();firstObservation="termination_poll_upper_bound";
            }
            ++checks;
            return motion->collisionQueries.load()>=limit||elapsed()>=budget;
        });
        const double searchStarted=elapsed();
        if(diagnostic)std::cerr<<"solve begin"<<std::endl;
        auto status=ss.solve(stop);
        if(diagnostic)std::cerr<<"solve complete"<<std::endl;
        const double searchSeconds=elapsed()-searchStarted;
        bool exact=ss.haveExactSolutionPath();
        if(exact) {if(first<0){first=elapsed();firstObservation="solve_return_upper_bound";}json p=json::array();for(auto*s:ss.getSolutionPath().getStates())p.push_back(point(s));paths.push_back(p);}
        // The adapter only exports the vertex count. Copying a complete PRM
        // graph here can consume the remaining short-tube budget after solve.
        const double statisticsStarted=elapsed();
        unsigned long vertices=0;std::string statisticsMethod="planner_data";
        if(auto*prm=dynamic_cast<og::PRM*>(planner.get())) {
            vertices=prm->milestoneCount();statisticsMethod="roadmap_milestone_count";
        } else if(auto*lazy=dynamic_cast<og::LazyPRM*>(planner.get())) {
            vertices=lazy->milestoneCount();statisticsMethod="roadmap_milestone_count";
        } else {
            ob::PlannerData data(si);planner->getPlannerData(data);vertices=data.numVertices();
        }
        const double statisticsSeconds=elapsed()-statisticsStarted;
        if(diagnostic)std::cerr<<"planner data complete"<<std::endl;
        const bool workExhausted=motion->collisionQueries.load()>=limit;
        const bool timeExhausted=elapsed()>=budget;
        const std::string reason=workExhausted?"work_limit":timeExhausted?"time_limit":"";
        json result={{"backend","OMPL"},{"version","2.0.1"},{"algorithm",algorithm},{"planner_class",planner->getName()},
          {"seed",seed},{"exact_solution",exact},{"planner_status",status.asString()},
          {"paths",paths},{"termination_checks",checks.load()},{"motion_checks",motion->calls.load()},
          {"vertices",vertices},{"first_geometric_solution_s",first},{"backend_elapsed_s",elapsed()},
          {"statistics_elapsed_s",statisticsSeconds},{"statistics_method",statisticsMethod},
          {"search_work_units",motion->collisionQueries.load()},{"search_work_limit",limit},
          {"search_work_unit","state_or_segment_collision_query"},{"budget_reason",reason.empty()?json(nullptr):json(reason)},
          {"collision_backend",solidCount?"FCL/0.7.0 + OBBRSS BVH + solid containment":"legacy AABB/capsule"},
          {"shaped_obstacles",solidCount},
          {"search_elapsed_s",searchSeconds},{"collision_elapsed_s",motion->collisionNanos.load()/1e9},{"collision_queries",motion->collisionQueries.load()},
          {"source_patches",algorithm=="aorrtc"?json::array({"ompl-pr-1471","aorrtc-numerical-guards"}):
                            algorithm=="eit_star"?json::array({"eitstar-continuous-motion"}):
                            algorithm=="prm_star"?json::array({"prm-final-exact-extraction"}):json::array()},
          {"first_geometric_solution_observation",firstObservation},
          {"termination",reason.empty()?(exact?"solution":"no_solution"):reason}};
        std::cout<<result.dump();return 0;
    } catch(const std::exception&e){std::cerr<<e.what();return 2;}
}
