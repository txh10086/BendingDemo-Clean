/* User-confirmed nominal centreline die radii. Backend independently validates. */
(()=>{
 const profile='onsite_fixed/1.0',radii={8:25,10:20,12:40},get=id=>document.getElementById(id);
 function sync(adjust=false){
  const fixed=get('bend-die-profile').value===profile,diameter=Number(get('diameter').value),required=radii[diameter];
  get('radius').readOnly=fixed;
  if(fixed&&required!==undefined&&adjust)get('radius').value=String(required);
  get('diameter').setCustomValidity(fixed&&required===undefined?'现场固定弯模仅支持8、10、12 mm管径':'');
  get('radius').setCustomValidity(fixed&&required!==undefined&&Math.abs(Number(get('radius').value)-required)>1e-8?'所选管径与现场固定弯模不匹配':'');
  get('bend-die-help').textContent=fixed?'现场固定弯模：8 mm→R25，10 mm→R20，12 mm→R40。R按管子中心线计；半径随管径自动选择。':'自定义/历史参数：保留原半径，仅作几何验证。现场加工请切换固定弯模。';
 }
 function load(p){
  get('bend-die-profile').value=p.bend_die_profile===profile||(!p.bend_die_profile&&radii[p.diameter_mm]===p.radius_mm)?profile:'custom';
  sync(false);
 }
 function apply(p){
  sync(false);
  if(get('bend-die-profile').value===profile){
   const radius=radii[p.diameter_mm];
   if(radius===undefined)throw Error('现场固定弯模仅支持8、10、12 mm管径');
   if(Math.abs(p.radius_mm-radius)>1e-8)throw Error(`${p.diameter_mm} mm管必须使用现场R${radius}弯模`);
   p.bend_die_profile=profile;
  }else delete p.bend_die_profile;
  return p;
 }
 get('diameter').addEventListener('input',()=>sync(true));
 get('bend-die-profile').addEventListener('change',()=>sync(true));
 window.bendDieControls={profile,radii,sync,load,apply};sync(false);
})();
