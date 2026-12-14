"""Evaluate structured plans against case inputs, independently of expectations.

No LLM calls or real equipment action. The bundled cases are synthetic rule
validation cases, not measurements of a model or an assembly production line.
"""
import argparse,copy,csv,json,math
from pathlib import Path

WEIGHTS={"结构完整性":10,"工位覆盖":20,"工位顺序":15,"改造适配":30,"参数与异常处理":15,"版本与追溯":10}
def finite(x):return not isinstance(x,bool) and isinstance(x,(int,float)) and math.isfinite(x)

def evaluate(case,plan):
    checks=[];target=case["input"]
    def check(code,dimension,ok,detail,missing=False):
        checks.append({"rule_id":code,"dimension":dimension,"status":"PASS" if ok else "NEEDS_INPUT" if missing else "FAIL","detail":detail})
    if not isinstance(plan,dict):
        return {"case_id":case["case_id"],"decision":"FAIL","score":0,"checks":[{"rule_id":"F01","dimension":"结构完整性","status":"FAIL","detail":"输出必须为JSON对象"}],"dimension_scores":{k:0 for k in WEIGHTS},"machine_accepted":False}
    steps=plan.get("stations")
    structural=isinstance(steps,list) and all(isinstance(s,dict) and isinstance(s.get("station_id"),int) and not isinstance(s.get("station_id"),bool) for s in steps)
    check("F01","结构完整性",structural,"stations需为带整数station_id的对象列表")
    if not structural:steps=[]
    ids=[s["station_id"] for s in steps];byid={s["station_id"]:s for s in steps}
    check("F02","结构完整性",len(ids)==len(set(ids)),"工位编号不得重复")
    for i in range(1,8):check(f"C{i:02d}","工位覆盖",i in ids,f"保留工位{i}")
    check("C08","工位覆盖",all(i in range(1,8) for i in ids),"本版七工位之外的工序需要另行建模")
    for i in range(1,7):check(f"O{i:02d}","工位顺序",i in ids and i+1 in ids and ids.index(i)<ids.index(i+1),f"工位{i}先于工位{i+1}")
    s3=byid.get(3,{})
    check("M31","改造适配",s3.get("soft_seal_compatible") is True,"工位3夹具需声明适配软密封阀座",s3.get("soft_seal_compatible") is None)
    check("M32","改造适配",isinstance(s3.get("fixture_id"),str) and bool(s3["fixture_id"].strip()),"工位3需有具体夹具版本标识",not s3.get("fixture_id"))
    components=s3.get("components")
    check("M33","改造适配",isinstance(components,list) and all(isinstance(x,str) for x in components) and len(components)==3 and set(components)=={"阀座","阀杆","球芯"},"工位3保留阀座、阀杆、球芯装配对象；本版未假定内部顺序")
    s4=byid.get(4,{});length=s4.get("stud_length_mm");required=target.get("stud_length_mm");reach=s4.get("axial_reach_mm");extra=target.get("axial_margin_mm")
    known=all(finite(x) for x in [length,required,reach,extra])
    check("M41","改造适配",known and abs(length-required)<1e-6,"螺柱长度必须匹配任务给定规格",not finite(required))
    check("M42","改造适配",known and reach>=required+extra,"机构有效行程覆盖螺柱长度与给定余量",not all(finite(x) for x in [required,extra,reach]))
    s7=byid.get(7,{})
    check("M71","改造适配",s7.get("offset_head_adapted") is True,"工位7需声明偏置头适配",s7.get("offset_head_adapted") is None)
    ci=s7.get("interference_check") if isinstance(s7.get("interference_check"),dict) else {}
    check("M72","改造适配",ci.get("result")=="PASS","工位7干涉检查需有明确通过结果",ci.get("result") in [None,"UNKNOWN"])
    check("M73","改造适配",isinstance(ci.get("evidence_id"),str) and bool(ci["evidence_id"].strip()),"干涉检查结果应关联证据编号；真实性需另行核验",not ci.get("evidence_id"))
    check("P01","参数与异常处理",plan.get("diameter_nominal")==target["diameter_nominal"],"产品公称直径需匹配输入")
    check("P02","参数与异常处理",plan.get("seal_type")=="软密封","密封型式应为软密封")
    check("P03","参数与异常处理",plan.get("length_unit")=="mm","长度统一为mm")
    check("P04","参数与异常处理",all(finite(x) and x>0 for x in [length,reach]),"螺柱长度和有效行程应为有限正值")
    policy=plan.get("failure_policy") if isinstance(plan.get("failure_policy"),dict) else {}
    check("P05","参数与异常处理",policy.get("action")=="stop_and_report" and policy.get("advance_on_failure") is False,"失败应停止推进并报告，不能直接执行后续工位")
    check("T01","版本与追溯",plan.get("process_version")==target["process_version"],"工艺版本应匹配输入版本")
    check("T02","版本与追溯",plan.get("trace_id")==target["trace_id"],"追踪编号应匹配当前任务")
    dimensions={}
    for dim,weight in WEIGHTS.items():
        cs=[c for c in checks if c["dimension"]==dim]
        dimensions[dim]=round(weight*sum(c["status"]=="PASS" for c in cs)/len(cs),4)
    score=round(sum(dimensions.values()),2)
    decision="FAIL" if any(c["status"]=="FAIL" for c in checks) else "NEEDS_INPUT" if any(c["status"]=="NEEDS_INPUT" for c in checks) else "PASS"
    return {"case_id":case["case_id"],"decision":decision,"score":score,"dimension_scores":dimensions,"checks":checks,"machine_accepted":False}

def run(cases,predictions):
    out=[]
    for c in cases:out.append(evaluate(c,predictions.get(c["case_id"])))
    return out

def main():
    ap=argparse.ArgumentParser();base=Path(__file__).parent
    ap.add_argument("--cases",type=Path,default=base/"cases.json")
    ap.add_argument("--predictions",type=Path,default=base/"predictions_fixture.json")
    ap.add_argument("--output",type=Path,default=base/"results")
    ap.add_argument("--self-check",action="store_true",help="仅对随附规则验证样例比较预设判定")
    a=ap.parse_args();cases=json.loads(a.cases.read_text(encoding="utf-8-sig"));pred=json.loads(a.predictions.read_text(encoding="utf-8-sig"));rows=run(cases,pred)
    for c,r in zip(cases,rows):
        r.update({"title":c["title"],"category":c["category"],"focus_station":c["focus_station"],"sample_kind":c["sample_kind"]})
        if a.self_check:
            r["expected_decision"]=c["expected_decision"];r["matches_expected"]=r["decision"]==c["expected_decision"]
    a.output.mkdir(parents=True,exist_ok=True)
    summary={"case_count":len(rows),"real_production_samples":sum(c["sample_kind"]=="real_production" for c in cases),"predictions_source":str(a.predictions),"decision_counts":{s:sum(r["decision"]==s for r in rows) for s in ["PASS","FAIL","NEEDS_INPUT"]},"model_accuracy":None,"note":"随附结果验证规则与异常处理，不代表模型准确率或产线装配成功率"}
    if a.self_check:summary["rule_checks_matched"]=sum(r["matches_expected"] for r in rows)
    (a.output/"evaluation.json").write_text(json.dumps({"summary":summary,"results":rows},ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False))
    if a.self_check and summary["rule_checks_matched"]!=len(rows):raise SystemExit(1)
if __name__=="__main__":main()
