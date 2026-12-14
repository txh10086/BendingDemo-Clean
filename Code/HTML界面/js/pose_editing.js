/* Rigid-pose editing math. Row-major matrices, column vectors, distances in meters. */
'use strict';
globalThis.PoseEditing=(()=>{
    const identity=()=>[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1];
    const states=new WeakMap();
    const keys=['geo_matrix','geo_pose','tmm','q','rpy','score','fit','support','rmse','quality_passed','manual_adjusted'];
    const clone=value=>value==null?value:JSON.parse(JSON.stringify(value));
    function snapshot(part){return Object.fromEntries(keys.map(key=>[key,clone(part[key])]));}
    function restore(part,value){for(const key of keys){if(value[key]===undefined)delete part[key];else part[key]=clone(value[key]);}}
    function state(part){if(!states.has(part))states.set(part,{original:snapshot(part),history:[]});return states.get(part);}
    function multiply(a,b){
        const out=new Array(16).fill(0);
        for(let r=0;r<4;r++)for(let c=0;c<4;c++)for(let k=0;k<4;k++)out[r*4+c]+=a[r*4+k]*b[k*4+c];
        return out;
    }
    function inverse(t){
        const out=identity();
        for(let r=0;r<3;r++)for(let c=0;c<3;c++)out[r*4+c]=t[c*4+r];
        for(let r=0;r<3;r++)out[r*4+3]=-(out[r*4]*t[3]+out[r*4+1]*t[7]+out[r*4+2]*t[11]);
        return out;
    }
    function transform(t,p){return [0,1,2].map(r=>t[r*4]*p[0]+t[r*4+1]*p[1]+t[r*4+2]*p[2]+t[r*4+3]);}
    function translate(t,axis,meters){const out=t.slice();for(let r=0;r<3;r++)out[r*4+3]+=t[r*4+axis]*meters;return out;}
    function rotate(t,axis,angle){
        const out=identity(),a=(axis+1)%3,b=(axis+2)%3,c=Math.cos(angle),s=Math.sin(angle);
        out[a*4+a]=c;out[a*4+b]=-s;out[b*4+a]=s;out[b*4+b]=c;
        return multiply(t,out);
    }
    function fields(m){
        const trace=m[0]+m[5]+m[10];let w,x,y,z,s;
        if(trace>0){s=2*Math.sqrt(trace+1);w=s/4;x=(m[9]-m[6])/s;y=(m[2]-m[8])/s;z=(m[4]-m[1])/s;}
        else if(m[0]>m[5]&&m[0]>m[10]){s=2*Math.sqrt(1+m[0]-m[5]-m[10]);w=(m[9]-m[6])/s;x=s/4;y=(m[1]+m[4])/s;z=(m[2]+m[8])/s;}
        else if(m[5]>m[10]){s=2*Math.sqrt(1+m[5]-m[0]-m[10]);w=(m[2]-m[8])/s;x=(m[1]+m[4])/s;y=s/4;z=(m[6]+m[9])/s;}
        else{s=2*Math.sqrt(1+m[10]-m[0]-m[5]);w=(m[4]-m[1])/s;x=(m[2]+m[8])/s;y=(m[6]+m[9])/s;z=s/4;}
        const norm=Math.hypot(w,x,y,z)*(w<0?-1:1),q=[w,x,y,z].map(v=>v/norm);
        const pitch=Math.asin(Math.max(-1,Math.min(1,-m[8])));
        const roll=Math.abs(Math.cos(pitch))>1e-7?Math.atan2(m[9],m[10]):Math.atan2(-m[6],m[5]);
        const yaw=Math.abs(Math.cos(pitch))>1e-7?Math.atan2(m[4],m[0]):0;
        const t=[m[3],m[7],m[11]];
        return {matrix_4x4:[0,1,2,3].map(r=>m.slice(r*4,r*4+4)),translation_m:t,translation_mm:t.map(v=>v*1000),quaternion_wxyz:q,xyz_quaternion_wxyz:[...t,...q],rpy_deg:[roll,pitch,yaw].map(v=>v*180/Math.PI)};
    }
    function apply(part,matrix){
        state(part);
        const pose=fields(matrix);part.geo_matrix=matrix.slice();part.geo_pose=pose;
        part.tmm=pose.translation_mm;part.q=pose.quaternion_wxyz;part.rpy=pose.rpy_deg;
        part.manual_adjusted=true;part.quality_passed=false;
        for(const key of ['score','fit','support','rmse'])part[key]=null;
    }
    function changed(part,before){return part.geo_matrix.some((v,i)=>Math.abs(v-before.geo_matrix[i])>1e-12);}
    function commit(part,before){
        if(!changed(part,before)){restore(part,before);return false;}
        const history=state(part).history;history.push(before);if(history.length>50)history.shift();return true;
    }
    function undo(part){const previous=state(part).history.pop();if(!previous)return false;restore(part,previous);return true;}
    function reset(part){const s=state(part);if(!part.manual_adjusted)return false;s.history.push(snapshot(part));if(s.history.length>50)s.history.shift();restore(part,s.original);return true;}
    function modelTransform(part){return multiply(part.geo_matrix,inverse(state(part).original.geo_matrix));}
    function columnMajor(m){return new Float32Array([0,1,2,3].flatMap(c=>[0,1,2,3].map(r=>m[r*4+c])));}
    function restoreOriginal(part,original){states.set(part,{original:clone(original),history:[]});}
    return {identity,snapshot,restore,state,multiply,inverse,transform,translate,rotate,fields,apply,changed,commit,undo,reset,modelTransform,columnMajor,restoreOriginal};
})();
